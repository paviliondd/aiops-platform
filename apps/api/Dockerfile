# Build context = THU MUC GOC cua repo (xem docker-compose.yml), vi API dung chung packages/*.
FROM python:3.12-slim

WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv:/srv/packages/scrubber:/srv/packages/actions-schema:/srv/workers/sandbox-runner

COPY apps/api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY apps/api/app ./app
COPY templates ./templates
COPY workers/sandbox-runner/aiops_sandbox ./workers/sandbox-runner/aiops_sandbox
COPY packages/scrubber/aiops_scrubber ./packages/scrubber/aiops_scrubber
COPY packages/actions-schema/aiops_actions ./packages/actions-schema/aiops_actions

# Chay bang user thuong, khong dung root
RUN chmod -R a+rX /srv/templates && useradd --create-home appuser
USER appuser
RUN python -c 'from app.iac_catalog import catalog; assert catalog()'

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
