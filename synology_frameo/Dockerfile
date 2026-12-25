FROM golang:1.26-alpine AS builder
RUN apk add --no-cache git
ARG UPSTREAM=4c5815eb314e1fde80805724b7bf7db506bc24b5
WORKDIR /src/unframeo
RUN git init -q && git fetch --depth=1 https://github.com/borje/unframeo.git "$UPSTREAM" \
    && git checkout --detach FETCH_HEAD && test "$(git rev-parse HEAD)" = "$UPSTREAM" \
    && go mod vendor && go mod verify \
    && CGO_ENABLED=0 go build -mod=vendor -trimpath -buildvcs=false -o /out/unframeo ./cmd/unframeo \
    && rm -rf .git
WORKDIR /src
COPY bridge.py Dockerfile LICENSE NOTICE ./
RUN tar -czf /out/source.tar.gz -C /src .

FROM alpine:3.23
LABEL org.opencontainers.image.source="https://github.com/dobrac/ha-frameo-sync" \
      org.opencontainers.image.licenses="GPL-3.0-or-later" \
      org.opencontainers.image.description="Synology and Google Photos to Frameo for Home Assistant OS"
RUN apk add --no-cache ca-certificates python3 py3-pillow
COPY --from=builder /out/unframeo /usr/local/bin/unframeo
COPY --from=builder /out/source.tar.gz /usr/share/frameo-sync/source.tar.gz
COPY --from=builder /src/unframeo/LICENSE /src/unframeo/NOTICE /usr/share/frameo-sync/unframeo/
COPY LICENSE NOTICE /usr/share/frameo-sync/
WORKDIR /app
COPY bridge.py ./
ENV PYTHONDONTWRITEBYTECODE=1
RUN python3 -c "import bridge" && test -x /usr/local/bin/unframeo
CMD ["python3","-u","/app/bridge.py"]
