; SonuAI NSIS installer — MUI2 wizard, per-user install, no elevation.
; Build the onedir app first, then run build_installer.cmd.

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "version.nsh" ; generated from core/version.py

!define APP_NAME "Sonu AI"
!define APP_EXE "SonuAI.exe"
!define APP_PUBLISHER "Titon Bala"
!define APP_URL "https://freelancertiton.me/"
!define APP_UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\SonuAI"
!define APP_INSTALL_KEY "Software\SonuAI"

Name "${APP_NAME} ${SONUAI_VERSION}"
OutFile "installer\SonuAI-Setup-${SONUAI_VERSION}.exe"
InstallDir "$PROFILE\AppData\Local\Programs\Sonu AI"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 128
Unicode true

!define MUI_ABORTWARNING
!define MUI_WELCOMEFINISHPAGE_BITMAP "assets\sonuai-welcome-sidebar.bmp"
!define MUI_HEADERIMAGE
!define MUI_HEADERIMAGE_BITMAP "assets\sonuai-installer-header.bmp"
!define MUI_HEADERIMAGE_RIGHT
!define MUI_ICON "assets\sonuai.ico"
!define MUI_UNICON "assets\sonuai.ico"
!define MUI_FINISHPAGE_TEXT "Sonu AI for PC + Android is installed and ready. Click Finish to open Titon Bala's developer site and launch the app."

Var InstallCompleted

VIProductVersion "${SONUAI_VERSION}.0"
VIAddVersionKey "ProductName" "${APP_NAME}"
VIAddVersionKey "ProductVersion" "${SONUAI_VERSION}"
VIAddVersionKey "CompanyName" "${APP_PUBLISHER}"
VIAddVersionKey "FileDescription" "SonuAI per-user installer"
VIAddVersionKey "LegalCopyright" "MIT License"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "LICENSE"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

Function .onInit
    StrCpy $InstallCompleted "0"
    SetShellVarContext current
    ReadRegStr $INSTDIR HKCU "${APP_INSTALL_KEY}" "InstallDir"
    ${If} $INSTDIR == ""
        ReadEnvStr $0 "LOCALAPPDATA"
        ${If} $0 == ""
            StrCpy $0 "$PROFILE\AppData\Local"
        ${EndIf}
        StrCpy $INSTDIR "$0\Programs\Sonu AI"
    ${EndIf}
FunctionEnd

Function .onInstSuccess
    StrCpy $InstallCompleted "1"
FunctionEnd

Function .onGUIEnd
    ${If} $InstallCompleted == "1"
        ; Keep CI's /S install smoke-test silent; user installs launch both targets after Finish.
        IfSilent finish_gui_end
        ExecShell "open" "${APP_URL}"
        ExecShell "open" "$INSTDIR\${APP_EXE}"
    ${EndIf}
finish_gui_end:
FunctionEnd

Section "Sonu AI application (required)" SEC_APP
    SectionIn RO
    SetOutPath "$INSTDIR"
    File /r "dist\SonuAI\*.*"
    WriteUninstaller "$INSTDIR\Uninstall.exe"

    WriteRegStr HKCU "${APP_INSTALL_KEY}" "InstallDir" "$INSTDIR"
    WriteRegStr HKCU "${APP_UNINSTALL_KEY}" "DisplayName" "${APP_NAME} ${SONUAI_VERSION}"
    WriteRegStr HKCU "${APP_UNINSTALL_KEY}" "DisplayVersion" "${SONUAI_VERSION}"
    WriteRegStr HKCU "${APP_UNINSTALL_KEY}" "Publisher" "${APP_PUBLISHER}"
    WriteRegStr HKCU "${APP_UNINSTALL_KEY}" "URLInfoAbout" "${APP_URL}"
    WriteRegStr HKCU "${APP_UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${APP_UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\Uninstall.exe"
    WriteRegStr HKCU "${APP_UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
    WriteRegDWORD HKCU "${APP_UNINSTALL_KEY}" "NoModify" 1
    WriteRegDWORD HKCU "${APP_UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

Section "Create a desktop shortcut" SEC_DESKTOP
    CreateShortCut "$DESKTOP\Sonu AI.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}"
SectionEnd

Section "-Start Menu shortcut"
    CreateDirectory "$SMPROGRAMS\Sonu AI"
    CreateShortCut "$SMPROGRAMS\Sonu AI\Sonu AI.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}"
    CreateShortCut "$SMPROGRAMS\Sonu AI\Uninstall Sonu AI.lnk" "$INSTDIR\Uninstall.exe" "" "$INSTDIR\Uninstall.exe" 0
SectionEnd

Function un.onInit
    SetShellVarContext current
FunctionEnd

Section "Uninstall"
    SetShellVarContext current
    Delete "$DESKTOP\Sonu AI.lnk"
    Delete "$SMPROGRAMS\Sonu AI\Sonu AI.lnk"
    Delete "$SMPROGRAMS\Sonu AI\Uninstall Sonu AI.lnk"
    RMDir "$SMPROGRAMS\Sonu AI"
    DeleteRegKey HKCU "${APP_UNINSTALL_KEY}"
    DeleteRegKey HKCU "${APP_INSTALL_KEY}"
    ; App user data is stored outside $INSTDIR and is intentionally not removed
    ; here. The separate retention/deletion policy is awaiting user approval.
    RMDir /r "$INSTDIR"
SectionEnd
