# Build from the verified and unpacked x86_64-unknown-linux-musl app.
FROM alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f
WORKDIR /opt/dataagent
COPY . .
RUN addgroup -S -g 10001 dataagent && adduser -S -D -u 10001 -G dataagent dataagent \
 && mkdir /data && chown 10001:10001 /data
ENV DATAAGENT_HOME=/data
USER 10001:10001
RUN ./install.sh
EXPOSE 8765
ENTRYPOINT ["/opt/dataagent/start.sh","--container"]
