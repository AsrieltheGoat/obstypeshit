@echo off

start python D:\obs\web\combined\app.py
timeout /t 3
start http://127.0.0.1:5000
exit