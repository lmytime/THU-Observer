# THU Observer

[English](README.md) · **简体中文**

macOS 天文台远程观测 VPN 客户端。通过 UDP 4500 发起 IPsec 连接，按域名分流观测流量。内置 Las Campanas Observatory（LCO）预设，也可添加兼容的天文台。

**[下载 macOS 通用安装包](https://github.com/lmytime/THU-Observer/releases/download/v0.2.1/THU-Observer-0.2.1-universal.pkg)** · [版本说明与校验值](https://github.com/lmytime/THU-Observer/releases/tag/v0.2.1)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/dark.png">
    <img src="docs/images/light.png" alt="THU Observer 的 LCO 连接页，VPN 设置和连接日志默认折叠" width="420">
  </picture>
</p>

## 开始观测

适用于 macOS 12 及以上版本，支持 Apple 芯片和 Intel。安装包已包含运行组件，无需单独安装 Python、Docker、Homebrew 或 strongSwan。

1. 断开旧版观测 VPN，退出旧程序。下载 Release 中的 `.pkg`，核对校验值后安装。当前版本未使用 Developer ID 签名，也未经过 Apple 公证，macOS 可能会阻止安装。
2. 从“应用程序”打开 **THU Observer**。选择 **LCO**，核对观测账号，输入天文台提供的当日密码和共享密钥。按需勾选保存到 macOS 钥匙串。
3. 点击 **连接**，在 macOS 系统提示中授权。客户端会依次检查路由、DNS 和观测网站。显示“观测网站可访问”后，点击 **打开观测网站**。网页自身可能仍需登录。
4. 观测结束后点击 **断开**，或退出应用。客户端会清理本次会话的路由、DNS 和系统代理例外。

要校验安装包，请将 `.pkg` 和 `SHA256SUMS` 下载到同一目录，然后在该目录运行以下命令。

```sh
shasum -a 256 -c SHA256SUMS
```

## 设置其他天文台

点击 **＋** 新建配置，或展开 [VPN 设置](docs/images/settings.png) 编辑已有配置。可保存多组配置，每次连接一个天文台。仅在获准使用的网络和账号上连接。

| 设置 | 填写方法 |
| --- | --- |
| 服务器地址 | 天文台提供的网关主机名或 IPv4 地址 |
| 组名 | 按天文台要求填写。内置 LCO 预设留空 |
| 分流域名 | 用逗号分隔。示例 `*.example.org` 包含根域及全部子域 |
| 内网 DNS | 可填天文台 DNS 的 IPv4 地址。留空时，内置引擎尝试从网关获取 |
| 观测网站 | 可选，填写分流域名内的 HTTPS 地址以启用自动检测 |

网关需支持 UDP 4500 上的 IKEv1 Main Mode、预共享密钥、XAuth 及兼容的 IPv4 主机路由。具体协商参数见 [兼容性说明](gui/README.md)。其他天文台的配置请向各自的技术支持确认。

## 分流与故障排查

默认仅将匹配域名解析出的 IPv4 地址及预设主机送入隧道，其他流量沿用本地网络或个人代理。多个域名共用同一个 IP 时会共用该路由。使用独立代理或加密 DNS 的应用可能需要单独设置例外。

**Clash Verge TUN** — 先开启 TUN，再连接 LCO。如果 Clash 为 `vpn.lco.cl` 返回 Fake-IP，THU Observer 会使用预设网关。检测到 Fake-IP 隧道接管网关时，应用会临时让网关这一个 IPv4 地址走物理网络。切换 TUN 模式或网络后，请断开并重新连接。

若日志仍提示路由冲突，请在 [TUN 路由排除](https://wiki.metacubex.one/config/inbound/tun/#route-exclude-address) 中追加 `139.229.100.249/32`。若观测网站仍解析为虚拟地址，在 Clash 默认黑名单模式下，将 `+.lco.cl` 加入 [Fake-IP 过滤列表](https://wiki.metacubex.one/en/config/dns/#fake-ip-filter)。请保留原有规则。自定义网关请使用天文台提供的真实 IPv4 地址或域名排除规则。

**管理员授权** — 应用启动后首次连接时授权，之后重连或切换配置会复用同一个辅助进程，直到应用或辅助进程退出。应用不会保存管理员密码。钥匙串仅用于保存观测凭据。

| 现象 | 建议检查 |
| --- | --- |
| 连接失败 | 展开 **连接日志**，检查网关解析、UDP 4500 占用、系统授权及当天的凭据 |
| 已连接但网站打不开 | 点 **重新检测**，核对内网 DNS、分流域名和网站地址 |
| 应用检测通过，浏览器打不开 | 检查浏览器的代理和安全 DNS 设置是否覆盖了系统分流 |

提交 [问题报告](https://github.com/lmytime/THU-Observer/issues) 时，请附 macOS 版本、芯片类型、应用版本和脱敏后的错误提示。请勿上传密码、共享密钥、完整连接日志或个人网络配置。

## 开发

原生界面与辅助进程位于 [gui/src](gui/src)。根目录的 Python 模块负责会话管理、DNS 和代理分流。[构建说明](gui/README.md#rebuild-on-apple-silicon) 列出了从源码构建通用安装包的依赖。安装包在应用的 `Contents/Resources` 中附带第三方许可说明和源码归档。

在已有 Python 3.14 的环境下，可以运行本地模拟测试，无需真实观测凭据。

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./gui/tests/run.sh
```

完成构建后，运行 `./gui/tests/run.sh dist/THU-Observer-0.2.1-universal.pkg` 还会检查安装包的文件、架构、签名和运行组件。此项检查使用构建环境中的 PyInstaller 依赖。

如需在终端使用 LCO 预设，先安装应用或本机 strongSwan，再运行 `./observe setup` 和 `./observe`。默认使用分流模式，按回车或 Ctrl-C 断开。
