FROM python:3.13-slim
ENV APP_ENV=production PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir --disable-pip-version-check --only-binary=:all: -r requirements.txt
COPY hobi/*.py ./hobi/
USER 10001:10001
EXPOSE 8787
CMD ["python", "-m", "hobi"]
