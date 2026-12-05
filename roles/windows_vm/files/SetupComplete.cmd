@echo off
rem The guest agent's VSS provider needs completed OOBE; specialize returns MSI 1603.
rem This hook runs as SYSTEM before sign-in, without autologon or network access.
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0Bootstrap.ps1"
exit /b %errorlevel%
