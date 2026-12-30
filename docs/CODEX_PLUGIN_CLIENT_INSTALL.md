# Codex 客户端插件更新（Windows / macOS）

当前客户端基线为 **0.12.8**。源码、服务端和客户端插件需要分别更新。
已打开的聊天可能沿用旧版 MCP 进程。安装后可在新聊天中核对版本，
必要时保存工作并重启 Codex。

## 打开工作台

发送单独一行 `/openfoam` 即可请求打开右侧工作台。若回车停在菜单里，
选 **OpenFOAM** 再发送，或用 `$openfoam` 搜索。旧文本 `/openfoam-workbench` 仍可用。
回车行为由客户端决定。已打开的同一页面优先复用，未确认面板可见时会给出链接。
追加算例全名可进入已配对的项目，例如 `/openfoam channel_flow_study`。
用 `local` 指定本机，或填写已登记的服务器名称。示例 `local channel_flow_study plan`
在已配对的本机上打开对应方案。一次指定不会切换默认服务器。未配对时只能打开首页。
未指定目标且默认 SSH 连接不可用时，可打开唯一通过检查的本机首页。指定目标后不会替换。
插件通过 `workbench_launch` 核对页面，Codex 再打开右侧标签页。没有面板工具时使用返回链接。

## 使用已构建的跨平台包

Windows 与 macOS 共用 `openfoam-workbench-plugin-0.12.8-preview.zip`，客户端只需
Node >=20 和支持本地插件的 Codex。通过 SSH 访问远程服务时需要 OpenSSH。
Mac 可以连接已启动的本机 Workbench。计算能力取决于实际绑定的运行环境。
[下载插件](https://github.com/zhuxu317/openfoam-workbench-community/releases/download/v0.12.8-preview/openfoam-workbench-plugin-0.12.8-preview.zip)，用[校验清单](https://github.com/zhuxu317/openfoam-workbench-community/releases/download/v0.12.8-preview/SHA256SUMS)核对 SHA-256。解压后将包含 `.agents` 的 `openfoam-workbench-plugin` 目录改名为 `openfoam-workbench-plugin-0.12.8`，放入主目录下的 `OpenFOAM` 文件夹，保留旧安装。

Windows（将路径替换为实际新解压目录）：

```powershell
$market = Join-Path $HOME 'OpenFOAM\openfoam-workbench-plugin-0.12.8'
codex plugin marketplace list
codex plugin marketplace add $market
codex plugin add openfoam-workbench@openfoam-workbench-preview --json
codex plugin list --json
```

macOS：

```sh
market="$HOME/OpenFOAM/openfoam-workbench-plugin-0.12.8"
codex plugin marketplace list
codex plugin marketplace add "$market"
codex plugin add openfoam-workbench@openfoam-workbench-preview --json
codex plugin list --json
```

`market` 必须直接包含 `.agents/plugins/marketplace.json`；ZIP 有
`openfoam-workbench-plugin/` 顶层目录时，应指向这一层。若 CLI 拒绝替换同名
marketplace，先记录其旧路径，仅移除 `openfoam-workbench-preview` 的市场登记，
再添加新目录并安装。不要手工覆盖 Codex 的受管理缓存，也不要移除其他市场。
本地市场不会因 `marketplace upgrade` 自动执行 Git pull 或重新构建。

保留 `~/.openfoam-workbench/`（Windows 为用户目录下同名文件夹），其中包括
client、credentials、device-key 和网关配置。更新不需要重新配对、撤销授权、关闭
现有网关、重启 Linux 服务或迁移 Case。旧包和旧源码可保留供回滚。

## 从源码构建

在独立且已核对的 checkout 中执行，避免把另一聊天未提交的修改混入交付包：

```sh
cd plugins/openfoam-workbench
npm ci
npm test
cd ../..
python scripts/package_codex_plugin.py --output /absolute/new-plugin.zip --marketplace-output /absolute/new-marketplace
```

Windows 使用本机绝对路径。打包器校验各 manifest 版本一致，构建 Node bundle、
第三方许可证与可选 Linux 安装资源，拒绝覆盖已有输出；不会安装插件、推送 Git
或部署服务端。ZIP 与 marketplace 目录包含同一组交付文件。

## 验收

1. `codex plugin list --json` 中该插件必须是 0.12.8 且 enabled，来源必须是新目录。
2. 核对安装缓存中的 manifest、MCP bundle、Skill 与交付目录哈希一致。
3. 在新进程或新聊天中检查 MCP initialize 返回 0.12.8，确认目录包括
   `workbench_launch`、`workbench_read_reference`、`workbench_sampling_questions` 和
   `workbench_read_geometry_annotation`。
4. 使用 `workbench_servers` 查看默认连接。用 `workbench_check_server` 检查指定配置，
   核对浏览器地址、工作区 ID 和版本。新配置需要用户在对应工作区单独授权。
   工具可见性和运行权限由连接的工作区分别确认。FM 退役、五版本 Case 环境绑定和
   native startup 的实际限制由当前服务端目录决定。
5. 不创建或修改 Case，不运行网格/求解器，也不把 Windows/Linux 验证写成 Mac 实机通过。

若 Mac 不可访问，可交付同一 ZIP 和哈希，但应明确记录“包已准备，Mac 安装待执行”。

官方安装/本地缓存说明：[Package your plugin](https://developers.openai.com/plugins/build/plugins)。

## Windows 上的 WSL 验收

在 Windows 上选择 WSL，填写已安装的发行版名称和 Linux 工作台的目录及两个端口。
已有安装先执行 `workbench_setup` 的 `inspect`，核对工作区、版本和算例根目录，再执行
`connect`。首次配对时在 Connections 核对授权码。用返回的本机地址打开侧栏。
插件通过同一个发行版进程转发服务，不需要公开端口。断开后重新连接已有工作区，
按任务编号查询状态，避免重复提交。

手工启动网页服务时，使用 `python scripts/workbench.py run web --port 5173 --backend-port 8000`，
将示例端口替换为该站实际端口。安装插件不等于已安装求解器。
通道验证只适用于已审核主机上获准的教学副本，普通启动默认关闭。
部署管理员可参阅[主机审核步骤](CODEX_HANDOFF.md#connection-and-host-review)。
