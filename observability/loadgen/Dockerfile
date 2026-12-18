FROM python:3.11-slim
RUN pip install --no-cache-dir httpx
COPY loadgen.py /loadgen.py
CMD ["python", "-u", "/loadgen.py"]
