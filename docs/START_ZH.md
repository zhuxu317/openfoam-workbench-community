# 从一个流道开始

**先试，不用安装。** 下载[离线演示](https://github.com/zhuxu317/openfoam-workbench-community/releases/download/v0.12.7-preview/Workbench-Demos-0.12.7.html)并用浏览器打开，或解压[源码](https://github.com/zhuxu317/openfoam-workbench-community/releases/download/v0.12.7-preview/openfoam-workbench-0.12.7-preview.zip)后双击 `frontend/public/demos.html`，切换到中文，选择流道算例。把入口速度从 0.020 调到 0.025 m/s，流量从 0.48 变成 0.60 L/min。这里按 40 × 10 mm 的截面积换算，无需启动求解器。

**再试参数研究。** 将最低流量分别设为 0.45、0.60、0.80 L/min，观察最低压降的可行工况从 DP2 变为 DP3，最后没有可行工况。三个点来自[历史计算](engineering/PARAMETER_STUDIES.md#channel-flow-acceptance)。

## 在自己的电脑启动

使用独立、无空格的英文目录。需要 Python 3.11 或 3.12、Node.js 22 或更新版本及 npm。Windows 用户在 WSL 中操作。首次启动会下载网页所需依赖。

```sh
python3 scripts/quickstart.py --install
```

若下载中断，网络恢复后在同一目录重试即可。点击终端中核验通过的地址。按 Ctrl+C 停止两个服务。再次使用时运行 `python3 scripts/quickstart.py`。已有安装请按[手动说明](DEPLOYMENT_LINUX.md)检查配置，保留原有算例和凭据。

## 创建独立算例

1. 无 OpenFOAM 时选择「仅浏览」。从「模板」选取流道起步模板，输入新名称，再确认创建。演示滑块的数值不会写入算例。
2. 打开分析工作区，查看入口、出口和预计的 24 × 12 × 2 个单元。重新打开时用「加载算例」选择刚才的名称。
3. 准备实际计算前，单独核对求解器版本、运行主机和操作权限。写入原生文件、生成网格与启动求解分别确认。

安装遇到问题时，记录系统版本、Python 和 Node.js 版本、失败的步骤和去掉敏感信息的错误提示。请勿上传完整算例、密钥或本机配置。
