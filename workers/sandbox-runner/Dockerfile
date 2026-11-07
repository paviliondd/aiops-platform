# Sandbox Runner image (muc 1.8): chua cac CLI de chay TRONG container tam thoi, khong chay tren may chu API.
#   Build:  docker build -t aiops-sandbox-runner:latest workers/sandbox-runner     (hoac: make sandbox-image)
#   Cong cu: kubectl, terraform, aws, az, gcloud, checkov, infracost  (OpenTofu/Trivy chua gom - xem README)
# Image khong co shell entrypoint: runner goi `docker run --entrypoint <tool> ...` voi argv (khong qua shell).
FROM python:3.12-slim-bookworm

ARG TARGETARCH
ARG KUBECTL_VERSION=1.37.0
ARG TERRAFORM_VERSION=1.9.8
ARG INFRACOST_VERSION=0.10.39
ARG GCLOUD_VERSION=497.0.0
ARG CHECKOV_VERSION=3.4.0
ARG AZURE_CLI_VERSION=2.91.0

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl unzip git jq \
 && rm -rf /var/lib/apt/lists/*

# ---- kubectl (xac minh sha256) ----
RUN set -eux; arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    base="https://dl.k8s.io/release/v${KUBECTL_VERSION}/bin/linux/${arch}"; \
    curl -fsSLo /usr/local/bin/kubectl "${base}/kubectl"; \
    echo "$(curl -fsSL "${base}/kubectl.sha256")  /usr/local/bin/kubectl" | sha256sum -c -; \
    chmod 0755 /usr/local/bin/kubectl

# ---- terraform (xac minh sha256 tu SHA256SUMS) ----
RUN set -eux; arch="${TARGETARCH:-$(dpkg --print-architecture)}"; cd /tmp; \
    z="terraform_${TERRAFORM_VERSION}_linux_${arch}.zip"; \
    curl -fsSLO "https://releases.hashicorp.com/terraform/${TERRAFORM_VERSION}/${z}"; \
    curl -fsSLO "https://releases.hashicorp.com/terraform/${TERRAFORM_VERSION}/terraform_${TERRAFORM_VERSION}_SHA256SUMS"; \
    grep " ${z}\$" "terraform_${TERRAFORM_VERSION}_SHA256SUMS" | sha256sum -c -; \
    unzip -q "${z}" terraform -d /usr/local/bin; chmod 0755 /usr/local/bin/terraform; rm -f /tmp/terraform_*

# ---- infracost (xac minh sha256) ----
RUN set -eux; arch="${TARGETARCH:-$(dpkg --print-architecture)}"; cd /tmp; \
    f="infracost-linux-${arch}.tar.gz"; \
    base="https://github.com/infracost/infracost/releases/download/v${INFRACOST_VERSION}"; \
    curl -fsSLO "${base}/${f}"; curl -fsSLO "${base}/${f}.sha256"; sha256sum -c "${f}.sha256"; \
    tar -xzf "${f}"; mv "infracost-linux-${arch}" /usr/local/bin/infracost; chmod 0755 /usr/local/bin/infracost; \
    rm -f /tmp/infracost-*

# ---- AWS CLI v2 (ban moi nhat, HTTPS; chua ghim phien ban/chu ky) ----
RUN set -eux; arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    case "${arch}" in amd64) a=x86_64;; arm64) a=aarch64;; *) echo "arch khong ho tro: ${arch}"; exit 1;; esac; \
    curl -fsSL -o /tmp/awscliv2.zip "https://awscli.amazonaws.com/awscli-exe-linux-${a}.zip"; \
    unzip -q /tmp/awscliv2.zip -d /tmp; /tmp/aws/install; rm -rf /tmp/aws /tmp/awscliv2.zip

# ---- Google Cloud CLI (tarball, HTTPS) ----
RUN set -eux; arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    case "${arch}" in amd64) g=x86_64;; arm64) g=arm;; *) echo "arch khong ho tro: ${arch}"; exit 1;; esac; \
    curl -fsSL -o /tmp/gcloud.tgz "https://dl.google.com/dl/cloudsdk/channels/rapid/downloads/google-cloud-cli-${GCLOUD_VERSION}-linux-${g}.tar.gz"; \
    tar -xzf /tmp/gcloud.tgz -C /opt; rm /tmp/gcloud.tgz; \
    /opt/google-cloud-sdk/install.sh --quiet --usage-reporting=false --path-update=false --command-completion=false; \
    ln -s /opt/google-cloud-sdk/bin/gcloud /usr/local/bin/gcloud

# ---- checkov va Azure CLI: moi cong cu mot virtualenv rieng (tranh xung dot phu thuoc) ----
RUN python -m venv /opt/checkov && /opt/checkov/bin/pip install "checkov==${CHECKOV_VERSION}" \
 && ln -s /opt/checkov/bin/checkov /usr/local/bin/checkov
RUN python -m venv /opt/azcli && /opt/azcli/bin/pip install "azure-cli==${AZURE_CLI_VERSION}" \
 && ln -s /opt/azcli/bin/az /usr/local/bin/az

# Kiem tra nhanh luc build: moi cong cu phai chay duoc
RUN kubectl version --client >/dev/null && terraform version >/dev/null && aws --version \
 && gcloud --version >/dev/null && az --version >/dev/null && checkov --version && infracost --version

# ---- Chay bang user thuong; goc la /work (tmpfs ghi duoc khi chay voi --read-only) ----
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin runner \
 && mkdir -p /work && chown 10001:10001 /work
ENV HOME=/work \
    TF_PLUGIN_CACHE_DIR=/work/.tfcache \
    TF_IN_AUTOMATION=1 \
    CHECKPOINT_DISABLE=1 \
    CLOUDSDK_CONFIG=/work/.gcloud \
    AZURE_CONFIG_DIR=/work/.azure \
    AWS_PAGER=""
USER 10001:10001
WORKDIR /work
LABEL org.opencontainers.image.title="aiops-sandbox-runner"
