# Rasta on the web, for any host that runs containers. From the project's folder:
#   docker build -f webapp/Dockerfile -t rasta-web .
#   docker run -p 8080:8080 -e MAPBOX_TOKEN=pk.... -e APK_URL=https://... rasta-web
FROM rust:1-slim-bookworm AS router
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pip && pip install --break-system-packages maturin==1.16.0
COPY rust/cch /cch
RUN cd /cch && maturin build --release --locked --compatibility linux -i python3 -o /wheel

FROM python:3.12-slim-bookworm AS maps
RUN apt-get update && apt-get install -y --no-install-recommends curl perl ca-certificates
COPY tools/get_data.sh /srv/tools/
RUN mkdir /srv/data && sh /srv/tools/get_data.sh

FROM python:3.12-slim-bookworm
COPY --from=router /wheel /wheel
RUN pip install --no-cache-dir "numpy>=2.3,<3" "requests>=2.32,<3" /wheel/*.whl && useradd -m rasta && mkdir /state && chown rasta /state
WORKDIR /srv
COPY --from=maps /srv/data /maps
COPY engine engine
COPY web web
COPY data/transit_lines.json data/
COPY data/cars data/cars
COPY webapp webapp
USER rasta
ENV HOST=0.0.0.0 PORT=8080 RASTA_MAPS=/maps RASTA_STATE=/state TRUST_PROXY=1 PYTHONUNBUFFERED=1
EXPOSE 8080
HEALTHCHECK --start-period=60s CMD python -c "import os,urllib.request as u;u.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/healthz',timeout=5)"
CMD ["python", "webapp/serve.py"]
