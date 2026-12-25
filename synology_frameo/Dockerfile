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

# Exercise the real CLI parser with no network, credentials or paired frame.
# The client validates all send arguments before looking up the frame.
RUN --network=none python3 - <<'PY'
import io, json, secrets, tempfile
from pathlib import Path
from PIL import Image
import bridge

with tempfile.TemporaryDirectory() as work:
    config = Path(work) / "unpaired.json"
    config.write_text(json.dumps({"private_key": secrets.token_hex(32)}))
    jpeg = io.BytesIO()
    Image.new("RGB", (16, 16)).save(jpeg, "JPEG")
    try:
        bridge.send(config, jpeg.getvalue(), 2**63 - 1)
    except bridge.Problem as error:
        if "No paired frame" not in str(error):
            raise
    else:
        raise RuntimeError("Unexpected success without a paired frame")
PY

CMD ["python3","-u","/app/bridge.py"]
