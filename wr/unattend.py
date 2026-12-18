"""Sinh unattend.xml: bỏ qua OOBE, tạo tài khoản, tự đăng nhập một lần để chạy hậu cài đặt."""
import base64
import re
from xml.sax.saxutils import escape

from .util import ToolError

BAD_USER = set('"/\\[]:;|=,+*?<>@%')
RESERVED = {"administrator", "guest", "defaultaccount", "system", "wdagutilityaccount", "none",
            "local service", "network service"}


def check_names(computer: str, user: str, password: str):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,14}", computer) or computer.isdigit() \
            or computer.endswith("-"):
        raise ToolError("Tên máy chỉ gồm chữ không dấu, số, dấu gạch ngang; tối đa 15 ký tự, "
                        "không được toàn số.")
    if not user or len(user) > 20 or set(user) & BAD_USER or user.strip(" .") != user:
        raise ToolError("Tên người dùng không hợp lệ (tối đa 20 ký tự, không chứa ký tự đặc biệt).")
    if user.lower() in RESERVED or user.lower() == computer.lower():
        raise ToolError("Tên người dùng trùng tên dành riêng của Windows hoặc trùng tên máy.")
    if len(password) > 127:
        raise ToolError("Mật khẩu quá dài.")


def _pw(password):
    # Windows Setup yêu cầu nối hậu tố "Password" rồi base64 UTF-16; đây là che mắt, không phải mã hóa.
    return base64.b64encode((password + "Password").encode("utf-16-le")).decode()


def build(computer, user, password, arch="amd64", lang="en-US", timezone="SE Asia Standard Time",
          region="vi-VN", no_bitlocker=False) -> str:
    check_names(computer, user, password)
    comp = (f'processorArchitecture="{arch or "amd64"}" publicKeyToken="31bf3856ad364e35" '
            'language="neutral" versionScope="nonSxS"')
    cmds = [r'reg add HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\OOBE /v BypassNRO /t REG_DWORD /d 1 /f']
    # Vào thẳng Desktop: bỏ trang hỏi quyền riêng tư và hoạt ảnh chào mừng
    cmds += [r'reg add HKLM\SOFTWARE\Policies\Microsoft\Windows\OOBE /v DisablePrivacyExperience /t REG_DWORD /d 1 /f',
             r'reg add HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System /v EnableFirstLogonAnimation'
             r' /t REG_DWORD /d 0 /f']
    if no_bitlocker:
        cmds.append(r'reg add HKLM\SYSTEM\CurrentControlSet\Control\BitLocker /v PreventDeviceEncryption'
                    r' /t REG_DWORD /d 1 /f')
    sync = "".join(f'<RunSynchronousCommand wcm:action="add"><Order>{i}</Order>'
                   f'<Path>{escape(c)}</Path></RunSynchronousCommand>' for i, c in enumerate(cmds, 1))
    u = escape(user)
    return f'''<?xml version="1.0" encoding="utf-8"?>
<unattend xmlns="urn:schemas-microsoft-com:unattend" xmlns:wcm="http://schemas.microsoft.com/WMIConfig/2002/State">
  <settings pass="specialize">
    <component name="Microsoft-Windows-Shell-Setup" {comp}>
      <ComputerName>{escape(computer)}</ComputerName>
      <TimeZone>{escape(timezone)}</TimeZone>
    </component>
    <component name="Microsoft-Windows-Deployment" {comp}>
      <RunSynchronous>{sync}</RunSynchronous>
    </component>
  </settings>
  <settings pass="oobeSystem">
    <component name="Microsoft-Windows-International-Core" {comp}>
      <InputLocale>0409:00000409</InputLocale>
      <SystemLocale>{escape(region)}</SystemLocale>
      <UILanguage>{escape(lang or "en-US")}</UILanguage>
      <UserLocale>{escape(region)}</UserLocale>
    </component>
    <component name="Microsoft-Windows-Shell-Setup" {comp}>
      <OOBE>
        <HideEULAPage>true</HideEULAPage>
        <HideOEMRegistrationScreen>true</HideOEMRegistrationScreen>
        <HideOnlineAccountScreens>true</HideOnlineAccountScreens>
        <HideWirelessSetupInOOBE>true</HideWirelessSetupInOOBE>
        <ProtectYourPC>3</ProtectYourPC>
      </OOBE>
      <UserAccounts>
        <LocalAccounts>
          <LocalAccount wcm:action="add">
            <Name>{u}</Name>
            <DisplayName>{u}</DisplayName>
            <Group>Administrators</Group>
            <Password><Value>{_pw(password)}</Value><PlainText>false</PlainText></Password>
          </LocalAccount>
        </LocalAccounts>
      </UserAccounts>
      <AutoLogon>
        <Enabled>true</Enabled>
        <LogonCount>1</LogonCount>
        <Username>{u}</Username>
        <Password><Value>{_pw(password)}</Value><PlainText>false</PlainText></Password>
      </AutoLogon>
      <FirstLogonCommands>
        <SynchronousCommand wcm:action="add">
          <Order>1</Order>
          <Description>WinRescue</Description>
          <CommandLine>cmd.exe /c C:\\WRPOST\\post.cmd</CommandLine>
        </SynchronousCommand>
      </FirstLogonCommands>
    </component>
  </settings>
</unattend>
'''
