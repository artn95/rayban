FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY glasses_server glasses_server
RUN useradd --uid 1000 app && install -d -o app /data
USER app
ENV DATA_DIR=/data
VOLUME /data
EXPOSE 8000
CMD ["uvicorn", "--factory", "glasses_server.app:create_app", "--host", "0.0.0.0", "--port", "8000"]
