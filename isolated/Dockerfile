FROM python:3.12-slim
ARG DEBIAN_MIRROR=https://mirrors.tuna.tsinghua.edu.cn
RUN sed -i "s|http://deb.debian.org|$DEBIAN_MIRROR|g" /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::By-Hash=false update && apt-get install -y --no-install-recommends \
    strongswan-charon strongswan-swanctl libcharon-extra-plugins libcharon-extauth-plugins \
    libstrongswan-standard-plugins curl microsocks iproute2 \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /app/
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY lco_vpn.py /app/
COPY isolated/start.sh /app/
ENTRYPOINT ["/bin/sh", "/app/start.sh"]
