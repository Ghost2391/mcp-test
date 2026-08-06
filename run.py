# -*- coding: utf-8 -*-
"""启动入口：uvicorn 运行 FastAPI 应用。用法：python run.py"""
import uvicorn

from app.main import app

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8181)