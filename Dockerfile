FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080
WORKDIR /opt/app
COPY --chown=10001:10001 preview/ ./preview/
USER 10001:10001
EXPOSE 8080
CMD ["python", "-m", "preview.app"]
