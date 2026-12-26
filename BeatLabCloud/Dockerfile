FROM python:3.12-slim
WORKDIR /app
RUN python -m pip install --no-cache-dir discord.py==2.7.1
COPY bot.py .
USER 10001
CMD ["python", "-u", "-B", "bot.py"]
