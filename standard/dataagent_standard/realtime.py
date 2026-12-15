"""Local live analysis. The current view, pending input and saved run are distinct."""

import asyncio
import json
import logging
import time
from collections import OrderedDict, deque
from hashlib import sha256
from threading import Event, RLock
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import StreamingResponse
from pydantic import Field, StringConstraints

from .analysis import Input, Plan
from .collaboration import Collaboration, resolve
from .duplex import DuplexGate
from .traces import TraceStore
from .workspace import Conflict, Missing, public_preview

Ref = Annotated[str, StringConstraints(pattern="^[a-f0-9]{32}$")]
Operation = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,80}$")]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
router = APIRouter(prefix="/api/analysis")


def uid():
    return uuid4().hex


class Start(Input):
    run: Ref


class Base(Input):
    run: Ref
    source_revision: str
    view_revision: int
    metric_version: int | None


class Turn(Input):
    base: Base
    op_id: Operation
    turn_seq: int = Field(gt=0, le=2**53 - 1)
    focus_ref: Ref | None = None
    voice_ref: Ref | None = None
    question: Question
    replaces: Operation | None = None
    plan: Plan | None = None
    collaboration: Collaboration | None = None


class Target(Input):
    generation: int


class Review(Target):
    proposal_ref: Ref
    accept: bool
    plan: Plan | None = None
    question: Question | None = None


class Revert(Target):
    base: Base


class Adopt(Revert):
    preview_ref: Ref
    op_id: Operation


class Session:
    """Serialize decisions, never hold the view lock during proposal or query execution."""

    def __init__(self, workspace, traces, root):
        self.ws, self.traces, self.root = workspace, traces, root
        self.key = root["source_id"]
        source = workspace.context(self.key)["source"]
        self.demo = source["demo"]
        self.safe_fields = {c["name"] for c in source["columns"]} if self.demo else set()
        self.dimensions = {
            f"d{i}": c["name"]
            for i, c in enumerate(source["columns"])
            if c["kind"] == "date" or (c["kind"] == "text" and c["distinct"] <= 100)
        }
        self.guidance = None
        self.used_model = False
        self.cancel = Event()
        self.id = uid()
        self.lock = RLock()
        self.gate = DuplexGate()
        self.voice_token = self.voice_input = None
        self.active_focus = self.interrupted_plan = None
        self.generation = self.turn_seq = self.revision = self.stream_seq = 0
        self.status = "ready"
        self.events = deque(maxlen=128)
        self.stack = deque(maxlen=5)
        self.operations = {}
        self.active = self.review = self.receipt = self.last = self.error = None
        self.touched = time.monotonic()
        self.bind_view()

    @property
    def view(self):
        return self.stack[-1][0] if self.stack else self.root

    def validate_preview(self):
        """Each preview retains its own provenance across later explanations."""
        self.ws.validate_live(self.root)
        revision = self.stack[-1][1] if self.stack else None
        if revision and self.ws.models.state()["revision"] != revision:
            raise Conflict("模型配置已变化，请回退并重新预览")

    def bind_view(self):
        metric = self.root.get("metric") or self.root.get("active_metric")
        self.base = Base(
            run=self.root["id"],
            source_revision=self.root["revision"],
            view_revision=self.revision,
            metric_version=metric and metric["version"],
        )
        plan = self.view["plan"]
        self.focus = {}
        if plan.get("group") and not plan.get("bucket"):
            for row in self.view["rows"]:
                if row["label"] is not None and row["rows"]:
                    self.focus[uid()] = {"field": plan["group"], "value": row["label"]}
        self.prior = plan

    def snapshot(self):
        with self.lock:
            return {
                "session": self.id,
                "status": self.status,
                "base": self.base.model_dump(),
                "generation": self.generation,
                "turn_seq": self.turn_seq,
                "stream_seq": self.stream_seq,
                "focus_refs": [{"ref": k, "label": v["value"]} for k, v in self.focus.items()],
                "preview_ref": self.view["id"] if self.stack else None,
                "review": self.review,
                "error": self.error,
                "guidance": self.guidance,
                "capabilities": ["local", "preview", "trace", "collaboration"],
            }

    def record(self, kind, *, generation=None, origin=None, **meta):
        gen = self.generation if generation is None else generation
        plan = self.prior
        filters = plan.get("filters", [])
        focus = [f["value"] for f in filters if f["field"] in ("区域", "渠道")]
        context = {
            "version": self.stream_seq + 1,
            "turn_seq": self.turn_seq,
            "model": self.used_model or "voice_epoch" in meta,
            "view_revision": self.revision,
            "focus": None,
            "group": None,
            "metric": None,
            "total": None,
        }
        if self.demo:
            # Even in the example workspace, the question and user-defined names are private.
            context.update(
                group=plan.get("group") if plan.get("group") in self.safe_fields else None,
                metric="营收"
                if (self.root.get("metric") or {}).get("origin") == "example"
                else None,
                total=self.view["current"]["total"]["value"],
                focus=" · ".join(str(value) for value in focus if value in self.sample_labels)
                or None,
            )
        if self.demo and kind == "guided" and self.guidance.get("label") in self.sample_labels:
            context["focus"] = self.guidance["label"]
        event_id = self.traces.append(
            self.id,
            kind=kind,
            generation=gen,
            context=context,
            meta={"filters": len(filters), **meta},
            parent=origin,
        )
        self.stream_seq += 1
        event = {
            "event_id": event_id,
            "stream_seq": self.stream_seq,
            "generation": gen,
            "type": "preview_ready" if kind == "preview" else kind,
        }
        if kind == "preview":
            event.update(
                preview_ref=self.view["id"],
                view_revision=self.revision,
                checked=True,
                persisted=False,
            )
        self.events.append(event)
        if gen == self.generation and "voice_epoch" not in meta:
            self.last = event_id
        return event_id

    sample_labels = frozenset(
        ["华东", "华南", "华北", "西南", "华中", "西北", "直营", "经销", "线上"]
    )

    def submit(self, body, tasks):
        with self.lock:
            fingerprint = sha256(body.model_dump_json().encode()).digest()
            if old := self.operations.get(body.op_id):
                if old[0] != fingerprint:
                    raise Conflict("操作编号已用于其他输入")
                return old[1]
            if self.status in ("closed", "adopted") or body.turn_seq <= self.turn_seq:
                raise Conflict("该输入已过期，请在当前视图继续")
            if body.voice_ref and self.voice_input != (body.voice_ref, body.question):
                raise Conflict("这段语音已过期，请重新提问")
            # A preview may complete before its notification reaches the page. Allow an
            # explicit replacement only of that direct predecessor on the very same base.
            replacing = bool(
                self.active
                and body.replaces == self.active.op_id
                and body.base == self.active.base
                and self.status in ("preview", "pending", "interrupted")
            )
            if body.base != self.base and not replacing:
                raise Conflict("视图已变化，请重新选择")
            focus = self.focus.get(body.focus_ref)
            if body.focus_ref and (not focus or body.base != self.base):
                # A completed but unseen preview has already rotated the reference map.
                # Allow precisely the reference accepted for its direct predecessor.
                if (
                    not replacing
                    or body.focus_ref != self.active.focus_ref
                    or not self.active_focus
                ):
                    raise Conflict("选区已过期，请重新选择")
                focus = self.active_focus
            if body.collaboration:
                if body.plan:
                    raise ValueError("协作请求不能同时指定手工计划")
                if body.collaboration.model_revision:
                    self.ws.models.active(body.collaboration.model_revision)
            self.ws.validate_live(self.root, body.plan)
            prior = self.interrupted_plan if replacing and self.interrupted_plan else self.prior
            if (
                replacing
                and focus
                and any(word in body.question for word in ("这个", "这里", "这一个", "这一项"))
            ):
                prior = self.active_prior
            if body.collaboration and body.collaboration.chart and not replacing:
                prior = {**prior, "chart": body.collaboration.chart}
            if replacing and self.status == "preview":
                self.stack.pop()
                self.revision += 1
                self.bind_view()
            self.generation += 1
            gen = self.generation
            self.cancel.set()
            self.cancel = Event()
            self.guidance = None
            self.used_model = False
            self.voice_input = None
            self.active = body
            self.active_focus, self.active_prior = focus, prior
            self.interrupted_plan = None
            self.turn_seq = body.turn_seq
            self.review = self.error = None
            self.status = "pending"
            self.gate.begin(gen, body.op_id)
            origin = self.record(
                "accepted",
                origin=body.voice_ref,
                input_id=f"T{body.turn_seq}",
                response_id=f"R{gen}",
                source_focus=focus["value"]
                if self.demo and focus and focus["value"] in self.sample_labels
                else None,
            )
            receipt = {
                "session": self.id,
                "op_id": body.op_id,
                "generation": gen,
                "after": self.stream_seq - 1,
            }
            self.operations[body.op_id] = (fingerprint, receipt)
            tasks.add_task(
                self.compute,
                gen,
                origin,
                body.question,
                prior,
                focus,
                body.plan,
                body.collaboration,
                self.cancel,
            )
            return receipt

    def outdated(self, gen, origin):
        if self.status == "closed":
            return True
        if gen == self.generation and self.status == "pending":
            return False
        self.record(
            "stale",
            generation=gen,
            origin=origin,
            reason="已被打断或被新一轮替代",
            decision="丢弃",
            response_id=f"R{gen}",
        )
        return True

    def compute(
        self, gen, origin, question, prior, focus, plan=None, options=None, cancel=None, method=None
    ):
        try:
            method = method or ("editor" if plan else "local")
            if not plan:
                if options:
                    with self.lock:
                        if self.outdated(gen, origin):
                            return
                        view = self.view
                        if options.model_revision:
                            method = "model"
                            self.used_model = True
                            origin = self.record(
                                "model", origin=origin, method="model", fields=len(self.dimensions)
                            )
                    reply = resolve(
                        self.ws,
                        self.root,
                        view,
                        prior,
                        focus,
                        question,
                        options,
                        self.dimensions,
                        cancel,
                    )
                else:
                    reply = self.ws.followup(self.key, question, self.root["id"], prior, focus)
                with self.lock:
                    if self.outdated(gen, origin):
                        return
                    if options and options.model_revision:
                        self.ws.models.active(options.model_revision)
                    if guidance := reply.get("guidance"):
                        self.ws.validate_live(self.root)
                        self.guidance = guidance
                        self.status = "guided"
                        self.prior = self.view["plan"]
                        self.record(
                            "guided", origin=origin, method=method, decision=guidance["anchor"]
                        )
                        return
                    if reply["review"]:
                        self.status = "review"
                        self.review = {
                            "proposal_ref": uid(),
                            "question": question,
                            "plan": reply["plan"],
                            "reason": reply["reason"],
                            "method": reply["method"],
                        }
                        self.record("review", origin=origin, reason="需要核对条件")
                        return
                    plan = Plan(**reply["plan"])
            with self.lock:
                if self.outdated(gen, origin):
                    return
                self.validate_provider()
                self.prior = plan.model_dump(exclude_none=True)
                origin = self.record("proposal", origin=origin, method=method)
                if not self.gate.accept(gen, self.active.op_id, "tool", 1):
                    raise Conflict("本次查询已失效")
                origin = self.record("query", origin=origin, tool="query")
            result = self.ws.preview(self.key, question, plan, self.root["id"], method)
            with self.lock:
                if self.outdated(gen, origin):
                    return
                self.validate_provider()
                self.ws.validate_live(self.root)
                revision = self.active.collaboration.model_revision if self.used_model else None
                self.stack.append((result, revision))
                self.revision += 1
                self.bind_view()
                self.status = "preview"
                self.record("preview", origin=origin, decision="只读预览")
        # A detached background task must always leave the pending state. Do not send
        # internal errors or user-controlled diagnostic details to the trace.
        except Exception as exc:  # noqa: BLE001
            with self.lock:
                if self.outdated(gen, origin):
                    return
                self.prior = self.view["plan"]
                self.status = "error"
                self.error = (
                    str(exc)[:200]
                    if isinstance(exc, (ValueError, Conflict, Missing))
                    else "预览计算失败，请重试"
                )
                logging.getLogger("dataagent").warning("preview failure: %s", type(exc).__name__)
                self.record("error", origin=origin, reason="计划或数据校验未通过")

    def validate_provider(self):
        if self.used_model:
            self.ws.models.active(self.active.collaboration.model_revision)

    def resolve(self, body, tasks):
        with self.lock:
            if (
                body.generation != self.generation
                or not self.review
                or body.proposal_ref != self.review["proposal_ref"]
            ):
                raise Conflict("这份条件已失效")
            if not body.accept:
                return self.interrupt(body)
            self.validate_provider()
            plan = body.plan or Plan(**self.review["plan"])
            method = self.review["method"] if plan == Plan(**self.review["plan"]) else "editor"
            self.ws.validate_live(self.root, plan)
            question = body.question or self.review["question"]
            self.review = None
            self.status = "pending"
            tasks.add_task(
                self.compute,
                self.generation,
                self.last,
                question,
                self.prior,
                None,
                plan,
                method=method,
            )
            return {"generation": self.generation, "after": self.stream_seq}

    def interrupt(self, body):
        with self.lock:
            if body.generation != self.generation or self.status not in (
                "pending",
                "review",
                "guided",
                "preview",
            ):
                return {"stopped": False, "backend": "unknown"}
            self.cancel.set()
            self.guidance = None
            self.gate.stop(body.generation)
            if self.status == "preview":
                self.interrupted_plan = self.prior
                self.stack.pop()
                self.revision += 1
                self.bind_view()
            else:
                self.prior = self.view["plan"]
            self.status = "interrupted"
            self.review = None
            self.record("interrupt", origin=self.last, reason="用户停止本轮")
            return {"stopped": True, "backend": "unknown"}

    def check_view(self, body):
        if (
            self.status in ("pending", "review", "closed", "adopted")
            or not self.stack
            or self.base != body.base
            or self.generation != body.generation
        ):
            raise Conflict("当前预览已变化，请核对最新结果")

    def revert(self, body):
        with self.lock:
            self.check_view(body)
            self.ws.validate_live(self.root)
            self.cancel.set()
            self.guidance = None
            self.gate.stop(self.generation)
            self.generation += 1
            self.revision += 1
            self.stack.pop()
            while (
                self.stack
                and self.stack[-1][1]
                and self.stack[-1][1] != self.ws.models.state()["revision"]
            ):
                self.stack.pop()
            self.bind_view()
            self.status = "preview" if self.stack else "ready"
            self.active = self.error = None
            self.record("reverted", origin=self.last)
            return self.snapshot()

    def adopt(self, body):
        with self.lock:
            if self.receipt and self.receipt[0] == body:
                return self.receipt[1]
            self.check_view(body)
            self.validate_preview()
            if self.view["id"] != body.preview_ref or body.op_id in self.operations:
                raise Conflict("请采用当前有效的预览")
            saved = self.ws.adopt_preview(self.key, self.view)
            self.cancel.set()
            self.guidance = None
            self.gate.stop(self.generation)
            self.record("adopted", origin=self.last, decision="保存到历史")
            self.status = "adopted"
            self.receipt = (body, {"run": saved["id"], "op_id": body.op_id})
            self.root = saved
            self.stack.clear()
            self.active = None
            self.bind_view()
            return self.receipt[1]

    def close(self):
        with self.lock:
            self.cancel.set()
            self.guidance = None
            self.gate.stop(self.generation)
            self.status = "closed"
            self.stack.clear()
            self.focus.clear()


class Sessions:
    """Bound temporary workspaces. Expiring one does not touch its trace or saved runs."""

    def __init__(self, ws):
        self.ws = ws
        self.traces = TraceStore(ws.home)
        self.items = OrderedDict()
        self.lock = RLock()

    def start(self, run):
        session = Session(self.ws, self.traces, self.ws.result(run))
        with self.lock:
            while len(self.items) >= 32:
                self.items.popitem(last=False)[1].close()
            self.items[session.id] = session
        return session.snapshot()

    def get(self, sid, remove=False):
        with self.lock:
            item = self.items.pop(sid, None)
            if item and time.monotonic() - item.touched <= 1800:
                item.touched = time.monotonic()
                if not remove:
                    self.items[sid] = item
                return item
            if item:
                item.close()
            raise Missing("实时会话已结束，请从分析历史重新打开")


@router.get("/traces")
def traces(request: Request):
    return {"sessions": request.app.state.analysis.traces.list_sessions()}


@router.get("/traces/{sid}")
def trace(request: Request, sid: str, after: int = 0, limit: int = 500):
    return request.app.state.analysis.traces.read(sid, after, limit)


@router.post("/sessions")
def start(request: Request, body: Start):
    return request.app.state.analysis.start(body.run)


@router.get("/sessions/{sid}")
def state(request: Request, sid: Ref):
    return request.app.state.analysis.get(sid).snapshot()


@router.post("/sessions/{sid}/turns", status_code=202)
def submit(request: Request, sid: Ref, body: Turn, tasks: BackgroundTasks):
    return request.app.state.analysis.get(sid).submit(body, tasks)


@router.post("/sessions/{sid}/reviews", status_code=202)
def review(request: Request, sid: Ref, body: Review, tasks: BackgroundTasks):
    return request.app.state.analysis.get(sid).resolve(body, tasks)


@router.post("/sessions/{sid}/interrupt")
def interrupt(request: Request, sid: Ref, body: Target):
    return request.app.state.analysis.get(sid).interrupt(body)


@router.post("/sessions/{sid}/adopt")
def adopt(request: Request, sid: Ref, body: Adopt):
    return request.app.state.analysis.get(sid).adopt(body)


@router.post("/sessions/{sid}/revert")
def revert(request: Request, sid: Ref, body: Revert):
    return request.app.state.analysis.get(sid).revert(body)


@router.delete("/sessions/{sid}")
def close(request: Request, sid: Ref):
    request.app.state.analysis.get(sid, remove=True).close()
    return {"closed": True}


@router.get("/sessions/{sid}/results/{ref}")
def result(request: Request, sid: Ref, ref: Ref):
    item = request.app.state.analysis.get(sid)
    with item.lock:
        if not item.stack or item.view["id"] != ref:
            raise Missing("该预览已失效")
        item.validate_preview()
        data = public_preview(item.view)
        for part in ("current", "prior"):
            if data[part]:
                data[part].pop("query", None)
        for part in ("metric", "active_metric"):
            if data.get(part):
                data[part] = {k: v for k, v in data[part].items() if k != "query"}
        return data


@router.get("/sessions/{sid}/results/{ref}/chart")
def chart(request: Request, sid: Ref, ref: Ref, kind: Literal["line", "bar", "table"]):
    rows = result(request, sid, ref)["rows"]
    return request.app.state.library.host.call(
        "data_visualize",
        chart=kind,
        points=[{"label": r["label"], "value": r["value"]} for r in rows],
    )


@router.get("/sessions/{sid}/events")
def stream(request: Request, sid: Ref, after: int = 0):
    item = request.app.state.analysis.get(sid)
    after = max(after, int(request.headers.get("last-event-id") or "0"))

    async def read(cursor):
        while True:
            with item.lock:
                batch = [e for e in item.events if e["stream_seq"] > cursor]
                pending = item.status == "pending"
            if batch and batch[0]["stream_seq"] != cursor + 1:
                yield 'data: {"type":"refresh"}\n\n'
                return
            for event in batch:
                cursor = event["stream_seq"]
                yield f"id: {cursor}\ndata: {json.dumps(event)}\n\n"
            if not pending:
                return
            await asyncio.sleep(0.04)

    return StreamingResponse(read(after), media_type="text/event-stream")
