FROM python:3.12-slim

COPY wheels /wheels

RUN python -m pip install --no-index --find-links=/wheels fastapi==0.115.6 uvicorn==0.34.0 pytest==8.3.4 httpx==0.28.1 pydantic==2.10.6 packaging==24.2

RUN python -m pip check

WORKDIR /work
