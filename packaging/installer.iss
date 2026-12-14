; Inno Setup script for the Igloo Expense Manager installer.
; Built by packaging\build-installer.bat or the "Windows installer" GitHub Actions workflow:
;   ISCC /DAppVersion=1.0.0 /DAndroidUrl=https://... packaging\installer.iss
; Installs for the current user only (no admin rights), into %LOCALAPPDATA%\Programs.
; Nothing secret is packaged: each person signs in to Perk with their own account after installing.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef AndroidUrl
  #define AndroidUrl ""
#endif

#define AppName "Igloo Expense Manager"
#define AppExe "IglooExpenseManager.exe"

[Setup]
AppId={{6C1F5E0B-8E3B-4F7C-9B0A-3D2E1F4A7C11}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Igloo Vision
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=dist
OutputBaseFilename=IglooExpenseManager-Setup-{#AppVersion}
SetupIconFile=build\app.ico
WizardSmallImageFile=build\wizard-small.bmp
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\IglooExpenseManager\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#if AndroidUrl != ""
Source: "build\phone-qr.bmp"; Flags: dontcopy
#endif

[InstallDelete]
; Remove the previous version's program files so nothing stale is left behind. Your data
; (%LOCALAPPDATA%\IglooExpenseManager) and Perk sign-in are not touched.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Open {#AppName} now"; Flags: nowait postinstall skipifsilent

[Code]
const
  AndroidUrl = '{#AndroidUrl}';

procedure OpenLink(Sender: TObject);
var
  Code: Integer;
begin
  ShellExec('open', AndroidUrl, '', '', SW_SHOWNORMAL, ewNoWait, Code);
end;

function AddText(Page: TWizardPage; Left, Top, Width: Integer; Text: String; Bold: Boolean): TNewStaticText;
begin
  Result := TNewStaticText.Create(Page);
  Result.Parent := Page.Surface;
  Result.AutoSize := False;
  Result.WordWrap := True;
  Result.Left := Left;
  Result.Top := Top;
  Result.Width := Width;
  Result.Caption := Text;
  if Bold then
    Result.Font.Style := [fsBold];
  Result.AdjustHeight;
end;

procedure InitializeWizard;
var
  Page: TWizardPage;
  Img: TBitmapImage;
  T: TNewStaticText;
  X, Y, W: Integer;
begin
  Page := CreateCustomPage(wpInfoAfter, 'Get the phone app',
    'Photograph receipts on your phone and they appear in Igloo Expense Manager by themselves.');
  X := 0;
  W := Page.SurfaceWidth;
  if AndroidUrl <> '' then
  begin
    ExtractTemporaryFile('phone-qr.bmp');
    Img := TBitmapImage.Create(Page);
    Img.Parent := Page.Surface;
    Img.AutoSize := True;
    Img.Bitmap.LoadFromFile(ExpandConstant('{tmp}\phone-qr.bmp'));
    Img.Left := 0;
    Img.Top := 0;
    X := Img.Width + ScaleX(16);
    W := Page.SurfaceWidth - X;
    T := AddText(Page, X, 0, W, 'Android', True);
    T := AddText(Page, X, T.Top + T.Height + ScaleY(4), W,
      'Scan this code with your phone''s camera to download Igloo Receipts, open the downloaded file and tap Install. ' +
      'If Android asks, allow installs from your browser.', False);
    T := AddText(Page, X, T.Top + T.Height + ScaleY(4), W, 'Open the download link on this computer', False);
    T.Font.Color := clBlue;
    T.Font.Style := [fsUnderline];
    T.Cursor := crHand;
    T.OnClick := @OpenLink;
    Y := T.Top + T.Height + ScaleY(12);
  end
  else
  begin
    T := AddText(Page, 0, 0, W, 'Android', True);
    T := AddText(Page, 0, T.Top + T.Height + ScaleY(4), W,
      'The download link for the Igloo Receipts app hasn''t been set up in this installer. ' +
      'Ask whoever shared this installer with you for the link.', False);
    Y := T.Top + T.Height + ScaleY(12);
  end;
  T := AddText(Page, X, Y, W, 'iPhone', True);
  T := AddText(Page, X, T.Top + T.Height + ScaleY(4), W,
    'There''s no iPhone app yet. Save receipt photos to a folder that syncs to this computer ' +
    '(Dropbox, OneDrive or iCloud Drive), then in Igloo Expense Manager use File > Add Folder and pick it.', False);
  T := AddText(Page, X, T.Top + T.Height + ScaleY(12), W,
    'You can show this again any time from Help > Get the phone app.', False);
end;
