# HelloGitHubTheme 部署镜像
# 零第三方依赖，仅需 Python 标准库；curl 供服务端抓取子进程使用
FROM python:3.12-slim

ENV TZ=Asia/Shanghai \
    PYTHONUNBUFFERED=1

# curl: server.py 抓取脚本以 curl 子进程方式调用
# apt 源换成腾讯云镜像（国内服务器直连 deb.debian.org 极慢；非腾讯云可换成 mirrors.aliyun.com 等）
RUN sed -i 's|deb.debian.org|mirrors.cloud.tencent.com|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends curl tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone

# Pillow: 图标下载后压缩为 256x256 WebP 依赖它；无 Pillow 会全部降级为 identicon 占位图
RUN pip install --no-cache-dir -i https://mirrors.cloud.tencent.com/pypi/simple Pillow

WORKDIR /app
COPY . .

EXPOSE 8080

CMD ["python3", "server.py", "--host", "0.0.0.0", "--port", "8080"]
