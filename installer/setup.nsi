; Установщик ВК-Конструктора: для текущего пользователя, без прав администратора.
Unicode true
!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "x64.nsh"
!ifdef NSIS_WIN32_MAKENSIS
  !define S "\"
!else
  !define S "/"
!endif
!ifndef VERSION
  !define VERSION "0.1.0"
!endif
!define NAME "ВК-Конструктор"
!define EXE "VK-Konstruktor.exe"
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\VK-Konstruktor"
Name "${NAME} ${VERSION}"
OutFile "${OUT}"
InstallDir "$LOCALAPPDATA\Programs\VK-Konstruktor"
InstallDirRegKey HKCU "Software\VK-Konstruktor" "Dir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
ManifestDPIAware true
VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1049 "ProductName" "${NAME}"
VIAddVersionKey /LANG=1049 "CompanyName" "ПМ «Тандем»"
VIAddVersionKey /LANG=1049 "FileDescription" "Установка ${NAME}"
VIAddVersionKey /LANG=1049 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1049 "LegalCopyright" "ПМ «Тандем»"
!define MUI_ICON "${ROOT}${S}data${S}icon.ico"
!define MUI_UNICON "${ROOT}${S}data${S}icon.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "Запустить ${NAME}"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Russian"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Нужна 64-разрядная Windows 10 или 11." /SD IDOK
    Abort
  ${EndIf}
FunctionEnd

; Программа запущена — её файл занят: просим закрыть, а не ставим половину файлов
!macro CLOSED un
Function ${un}WaitClosed
  retry:
  IfFileExists "$INSTDIR\${EXE}" 0 free
  ClearErrors
  FileOpen $0 "$INSTDIR\${EXE}" a
  IfErrors 0 closeit
  MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "${NAME} запущен. Закройте программу и нажмите «Повтор»." /SD IDCANCEL IDRETRY retry
  Abort
  closeit:
  FileClose $0
  free:
FunctionEnd
!macroend
!insertmacro CLOSED ""
!insertmacro CLOSED "un."

Section "Программа"
  Call WaitClosed
  SetOutPath "$INSTDIR"
  RMDir /r "$INSTDIR\_internal"
  File /r "${DIST}${S}*.*"
!if /FileExists "${ROOT}${S}data${S}fonts${S}GOST_type_B.ttf"
  ; чертёжный шрифт — для текущего пользователя; в публичный репозиторий и выпуски его не кладём (© АСКОН)
  SetOutPath "$LOCALAPPDATA\Microsoft\Windows\Fonts"
  SetOverwrite off
  File "${ROOT}${S}data${S}fonts${S}GOST_type_B.ttf"
  SetOverwrite on
  WriteRegStr HKCU "Software\Microsoft\Windows NT\CurrentVersion\Fonts" "GOST type B (TrueType)" "$LOCALAPPDATA\Microsoft\Windows\Fonts\GOST_type_B.ttf"
  System::Call 'gdi32::AddFontResourceW(w "$LOCALAPPDATA\Microsoft\Windows\Fonts\GOST_type_B.ttf")'
!endif
  SetOutPath "$INSTDIR"
  CreateShortcut "$SMPROGRAMS\${NAME}.lnk" "$INSTDIR\${EXE}"
  CreateShortcut "$DESKTOP\${NAME}.lnk" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "Software\VK-Konstruktor" "Dir" "$INSTDIR"
  WriteRegStr HKCU "Software\Classes\.vkproj" "" "VKKonstruktor.Project"
  WriteRegStr HKCU "Software\Classes\VKKonstruktor.Project" "" "Проект ВК-Конструктора"
  WriteRegStr HKCU "Software\Classes\VKKonstruktor.Project\DefaultIcon" "" "$INSTDIR\${EXE},0"
  WriteRegStr HKCU "Software\Classes\VKKonstruktor.Project\shell\open\command" "" '"$INSTDIR\${EXE}" "%1"'
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "${NAME}"
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNKEY}" "Publisher" "ПМ «Тандем»"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU "${UNKEY}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNKEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNKEY}" "EstimatedSize" "$0"
SectionEnd

; Проекты, база и настройки (%APPDATA%\VK-Konstruktor) и шрифт при удалении остаются
Section "Uninstall"
  Call un.WaitClosed
  Delete "$SMPROGRAMS\${NAME}.lnk"
  Delete "$DESKTOP\${NAME}.lnk"
  RMDir /r "$INSTDIR\_internal"
  Delete "$INSTDIR\${EXE}"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNKEY}"
  DeleteRegKey HKCU "Software\VK-Konstruktor"
  DeleteRegKey HKCU "Software\Classes\VKKonstruktor.Project"
  DeleteRegKey HKCU "Software\Classes\.vkproj"
SectionEnd
