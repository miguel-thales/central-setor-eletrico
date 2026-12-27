@echo off
rem Roda um comando da central. Exemplos: central.bat situacao  |  central.bat atualizar  |  central.bat montar
rem Na primeira vez cria o ambiente do Python fora do projeto, para a pasta poder mudar de lugar.
setlocal
if not defined CENTRAL_VENV set "CENTRAL_VENV=%USERPROFILE%\.central-energia\venv"
set "PY=%CENTRAL_VENV%\Scripts\python.exe"
if exist "%PY%" goto bibliotecas

set "BASE="
python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "BASE=python"
if not defined BASE py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && set "BASE=py -3"
if not defined BASE (
  echo Nao encontrei o Python 3.11 ou mais novo. Instale em https://www.python.org/downloads/ e tente de novo.
  exit /b 1
)
echo Preparando o ambiente em %CENTRAL_VENV%
%BASE% -m venv "%CENTRAL_VENV%"
if errorlevel 1 (
  echo Nao consegui criar o ambiente do Python.
  exit /b 1
)

:bibliotecas
fc /b "%~dp0requirements.txt" "%CENTRAL_VENV%\requirements.txt" >nul 2>nul
if not errorlevel 1 goto rodar
echo Instalando as bibliotecas. So acontece na primeira vez ou quando a lista muda.
"%PY%" -m pip install --disable-pip-version-check -q -r "%~dp0requirements.txt"
if errorlevel 1 (
  echo A instalacao falhou. Se a rede da empresa usa proxy, peca a TI o endereco e configure a variavel HTTPS_PROXY.
  exit /b 1
)
copy /y "%~dp0requirements.txt" "%CENTRAL_VENV%\requirements.txt" >nul

:rodar
set "PYTHONPATH=%~dp0"
"%PY%" -m central %*
exit /b %errorlevel%
