@echo off
chcp 65001 >nul
setlocal EnableExtensions
title Extracao EC
set "BASE=%~dp0"
set "PY=%BASE%venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%BASE%.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [ERRO] Python do venv nao encontrado em "%BASE%venv\Scripts\python.exe".
    echo Crie o ambiente virtual antes de executar.
    if "%~1"=="" pause
    exit /b 1
)

set "INTERATIVO=0"
if "%~1"=="" set "INTERATIVO=1"

if /i "%~1"=="intus" goto INTUS
if /i "%~1"=="tasy" goto TASY
if /i "%~1"=="ambos" goto AMBOS
if /i "%~1"=="todos" goto AMBOS
if "%~1"=="" goto MENU
echo [ERRO] Opcao invalida: %~1
echo Uso: executar.bat [intus^|tasy^|ambos]
exit /b 2

:MENU
cls
echo ============================================
echo    EXTRACAO EC
echo ============================================
echo.
echo  [1] Intus  - somente AGUDO (MySQL)
echo  [2] Tasy   - somente CRONICO (1033 + consolidacao)
echo  [3] Ambos  - Intus e depois Tasy
echo  [0] Sair
echo.
echo ============================================
set /p "opcao=Selecione uma opcao: "
if "%opcao%"=="1" goto INTUS
if "%opcao%"=="2" goto TASY
if "%opcao%"=="3" goto AMBOS
if "%opcao%"=="0" goto SAIR
echo Opcao invalida!
pause
goto MENU

:INTUS
echo.
echo [EXECUCAO] Intus.py - AGUDO
"%PY%" "%BASE%Intus.py"
set "RC=%ERRORLEVEL%"
goto FIM

:TASY
echo.
echo [EXECUCAO] Tasy_1033.py - CRONICO
"%PY%" "%BASE%Tasy_1033.py"
set "RC=%ERRORLEVEL%"
goto FIM

:AMBOS
echo.
echo [EXECUCAO] Importacao.py - Intus + Tasy_1033
"%PY%" "%BASE%Importacao.py"
set "RC=%ERRORLEVEL%"
goto FIM

:FIM
echo.
if "%RC%"=="" set "RC=0"
if not "%RC%"=="0" echo [FIM] Codigo de saida: %RC%
if "%INTERATIVO%"=="1" (
    echo.
    pause
)
exit /b %RC%

:SAIR
exit /b 0
