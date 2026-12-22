; PB-290 (W6-A): the uninstaller keeps the user's data and says where it is. Rendered per line by
; scripts/line-config.mjs into hooks.gen.nsh (installerHooks of the Tauri NSIS bundle). It deletes nothing.
; A manual install over an older version runs the old uninstaller without /UPDATE (reinstall.nsh), so the
; text must read right both for a real uninstall and for that upgrade. No box for /UPDATE, /P or /S.
!macro NSIS_HOOK_POSTUNINSTALL
  DetailPrint "{{PRODUCT}} program files were removed. Your data stays where it was."
  DetailPrint "Settings, logs and the speech engine: $APPDATA\{{DATA}} (or the folder named in its location.json if you moved it)"
  DetailPrint "Calls and notes: $DOCUMENTS\{{PRODUCT}}"
  DetailPrint "Claude key: Windows Credential Manager, entry {{CRED}}/claude_api"
  ${If} $UpdateMode <> 1
  ${AndIf} $PassiveMode <> 1
    MessageBox MB_OK|MB_ICONINFORMATION "{{PRODUCT}} program files were removed. Your data stays where it was:$\r$\n$\r$\nSettings, logs and the speech engine: $APPDATA\{{DATA}} (or the folder named in its location.json if you moved it)$\r$\nCalls and notes: $DOCUMENTS\{{PRODUCT}}$\r$\nClaude key: Windows Credential Manager, entry {{CRED}}/claude_api$\r$\n$\r$\nIf you are installing a newer {{PRODUCT}}, it uses this data again. To remove the data, delete these yourself." /SD IDOK
  ${EndIf}
!macroend
