"""Authenticated per-upload reviews. Keep staging files out of the persistent workspace."""

from contextlib import contextmanager
from threading import Event, Lock, Timer
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import StringConstraints

from .explore import Adjustment, Explore, Selection
from .planner import Clarify
from .workspace import Conflict, Missing

router = APIRouter(prefix="/api/workbooks")
Key = Annotated[str, StringConstraints(pattern="^[a-f0-9]{32}$")]


class _Session:
    def __init__(self, review):
        self.review = review
        self.lock = Lock()
        self.stop = None
        self.timer = None


class Reviews:
    def __init__(self, ws):
        self.ws = ws
        self.items = {}
        self.lock = Lock()

    def start(self, name, stream, table, previous):
        review = self.ws.review_workbook(name, stream, table, previous)
        item = _Session(review)
        with self.lock:
            self.items[review.key] = item
            self._arm(item)
        return review.describe()

    def _arm(self, item):
        # An active operation owns its lease. Only idle reviews expire.
        timer = Timer(1800, lambda: self.discard(item.review.key, timer))
        timer.daemon = True
        item.timer = timer
        timer.start()

    def discard(self, key, timer=None):
        with self.lock:
            item = self.items.get(key)
            if not item or (timer and item.timer is not timer):
                return
            del self.items[key]
            if item.stop:
                item.stop.set()
            if item.timer:
                item.timer.cancel()
        with item.lock:
            item.review.book.close()

    def close(self):
        for key in list(self.items):
            self.discard(key)

    @contextmanager
    def use(self, key, version=None, *, finish=False, exploring=False):
        with self.lock:
            item = self.items.get(key)
            if not item:
                raise Missing("工作簿预览已结束，请重新选择文件")
            if not item.lock.acquire(blocking=False):
                raise Conflict("工作簿正在处理，请稍后重试")
            item.timer.cancel()
            item.timer = None
            if exploring:
                item.stop = Event()
        done = False
        try:
            if version is not None and item.review.version != version:
                raise Conflict("预览已更新，请核对最新范围")
            yield item
            done = finish
        finally:
            with self.lock:
                item.stop = None
                if key in self.items:
                    if done:
                        del self.items[key]
                        item.review.book.close()
                    else:
                        self._arm(item)
                item.lock.release()


@router.post("/{key}/explore")
def explore(request: Request, key: Key, body: Explore):
    reviews = request.app.state.reviews
    with reviews.use(key, exploring=True) as item:
        try:
            return item.review.explore(reviews.ws.models, body, item.stop)
        except Clarify as exc:
            message = "已停止探索" if item.stop.is_set() else str(exc)
            return {**item.review.describe(), "notice": message.rstrip("。") + "。当前预览已保留。"}


@router.post("/{key}/stop")
def stop(request: Request, key: Key):
    reviews = request.app.state.reviews
    with reviews.lock:
        item = reviews.items.get(key)
        if item and item.stop:
            item.stop.set()
            return {"stopped": True}
    return {"stopped": False}


@router.post("/{key}/adjust")
def adjust(request: Request, key: Key, body: Adjustment):
    with request.app.state.reviews.use(key, body.version) as item:
        return item.review.adjust(body)


@router.post("/{key}/local")
def reset(request: Request, key: Key):
    with request.app.state.reviews.use(key) as item:
        return item.review.restore()


@router.post("/{key}/import")
def save(request: Request, key: Key, body: Selection):
    reviews = request.app.state.reviews
    with reviews.use(key, body.version, finish=True) as item:
        return reviews.ws.save_workbook(item.review, body)


@router.delete("/{key}")
def discard(request: Request, key: Key):
    request.app.state.reviews.discard(key)
    return {"closed": True}
