@echo off
rem Abre a central no navegador. Deixe esta janela aberta enquanto usar.
title Central do Setor Eletrico
call "%~dp0central.bat" servir --abrir %*
if not errorlevel 1 exit /b 0
echo.
if not defined CENTRAL_SEM_PAUSA pause
exit /b 1
