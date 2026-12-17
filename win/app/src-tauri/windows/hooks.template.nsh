; PB-290 (W6-A): the uninstaller keeps the user's data and says where it is. Rendered per line by
; scripts/line-config.mjs into hooks.gen.nsh (installerHooks of the Tauri NSIS bundle). It deletes nothing.
!macro NSIS_HOOK_POSTUNINSTALL
  DetailPrint "{{PRODUCT}} was removed. Your data was kept."
  DetailPrint "Settings, logs and the speech engine: $APPDATA\{{DATA}}"
  DetailPrint "Calls and notes: $DOCUMENTS\{{PRODUCT}}"
  DetailPrint "Claude key: Windows Credential Manager, entry {{CRED}}"
  ${If} $UpdateMode <> 1
    MessageBox MB_OK|MB_ICONINFORMATION "{{PRODUCT}} was removed. Your data was kept:$\r$\n$\r$\nSettings, logs and the speech engine: $APPDATA\{{DATA}}$\r$\nCalls and notes: $DOCUMENTS\{{PRODUCT}}$\r$\nClaude key: Windows Credential Manager, entry {{CRED}}$\r$\n$\r$\nDelete them yourself if you want them gone." /SD IDOK
  ${EndIf}
!macroend
