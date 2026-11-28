FROM node:22-alpine AS frontend
WORKDIR /ui
COPY frontend/package.json ./
RUN npm install --no-audit --no-fund
COPY frontend/ .
RUN npm run build
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py simulator.py inventory.py weather.py external.py ./
COPY tests/ ./tests/
COPY --from=frontend /ui/dist ./frontend/dist
CMD ["uvicorn","app:app","--host","0.0.0.0","--port","8000"]
