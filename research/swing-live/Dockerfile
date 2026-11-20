FROM python:3.12-slim
# Same versions as the research venv the backtests ran on.
RUN pip install --no-cache-dir pandas==3.1.1 numpy==2.5.4 yfinance==1.8.0 matplotlib==3.11.2
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Asia/Kolkata
WORKDIR /app/research/swing-live
CMD ["python", "serve.py"]
