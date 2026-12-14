@echo off
setlocal
cd /d "%~dp0"
if exist "data" echo stop>"data\stop.request"
