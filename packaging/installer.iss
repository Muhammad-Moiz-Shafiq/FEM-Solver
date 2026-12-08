; Inno Setup script: wraps dist\FEMSolver into a normal Windows installer.
;   iscc /DAppVersion=0.1.0 packaging\installer.iss

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6609FFBA-C68B-4828-96E8-19794489B9A3}
AppName=FEM Solver
AppVersion={#AppVersion}
AppVerName=FEM Solver {#AppVersion}
AppPublisher=FEM Solver
AppPublisherURL=https://github.com/Muhammad-Moiz-Shafiq/FEM-Solver
DefaultDirName={autopf}\FEM Solver
DefaultGroupName=FEM Solver
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=FEMSolver-Setup-{#AppVersion}
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\FEMSolver.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Per-user install by default, so it works on lab PCs without admin rights.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\FEMSolver\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\FEM Solver"; Filename: "{app}\FEMSolver.exe"
Name: "{group}\Uninstall FEM Solver"; Filename: "{uninstallexe}"
Name: "{autodesktop}\FEM Solver"; Filename: "{app}\FEMSolver.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\FEMSolver.exe"; Description: "{cm:LaunchProgram,FEM Solver}"; Flags: nowait postinstall skipifsilent
