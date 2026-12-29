# Properties 经典算例验收

三个配置用于验收属性编辑、单位、保存与原生文件的对应关系。
它们使用现有版本适配器；配置中的 `parameters` 是工程输入，不会自动创建优化设计变量。
直接文件编辑仍通过原有源码编辑器完成。

已创建三个独立的已保存验收算例，可在 [Workbench](http://127.0.0.1:8771/) 的
Load Case 中按以下名称查找：

| 算例 | 名称 |
| --- | --- |
| 层流通道 | `properties_review_channel_20261026` |
| SST 后向台阶 | `properties_review_step_20261026` |
| 受热空气箱 | `properties_review_thermal_20261026` |

当前入口对应 参考主机，已找到 stock v2306 和 v2606 rc2 安装，但 Workbench
尚未注册这两套版本适配；现有 v2206 profile 的路径在该主机不可用。
这些浏览器算例只保存设置，尚无原生字典和网格；blockMesh 来源以 Mesh 为主要视图，
不显示替代几何。下面的运行节点是完成对应版本适配后的后续步骤。
页面检查、API 保存和原生执行需要分别核对。

## 层流通道：时间变化的抛物线入口

配置：[laminar-channel/configuration.json](laminar-channel/configuration.json)。
域为 0.3 × 0.04 × 0.01 m，网格 24 × 12 × 2，运动黏度 10⁻⁶ m²/s。
入口平均速度在 0–0.01 s 为零，0.01–0.02 s 升至 0.02 m/s，随后保持。
抛物线的峰值为平均值的 1.5 倍。压力是运动学压力，单位 m²/s²。

```mermaid
flowchart LR
  A[打开层流通道] --> B[Mesh / Controls<br/>24 × 12 × 2]
  B --> C[Boundary xmin / Edit<br/>入口时间表与抛物线预览]
  C --> D[Numerics<br/>deltaT = 0.005 s<br/>endTime = 0.04 s]
  D --> E[Save 保存设置<br/>单独预览并确认准备原生文件]
  E --> F{计算环境可用?}
  F -->|是| G[生成网格 / checkMesh<br/>576 cells]
  G --> H[pimpleFoam<br/>8 个时间步启动检查]
  F -->|否| I[保留已保存设置<br/>显示待准备状态]
```

验收：展开边界 Edit 后修改时间表；切换节点再返回，草稿仍在。
检查图中的平均/峰值、物理坐标与单位。保存后重新打开，数值一致。
检查源码入口能定位到正确的场文件；浏览节点不生成网格或启动求解。

## SST 后向台阶：稳态迭代、边界场与网格失效

配置：[sst-backward-step/configuration.json](sst-backward-step/configuration.json)。
保留 v2206 源台阶的六个块、八个 patch，步高 0.0127 m。
入口为 +X 方向 44.2 m/s，直接给定 k 与 omega；压力单位仍为 m²/s²。

```mermaid
flowchart LR
  A[打开后向台阶] --> B[Boundary inlet<br/>展开 U / k / omega]
  B --> C[Numerics<br/>SIMPLE 50 次迭代<br/>松弛与残差设置]
  C --> D[Save 保存设置<br/>单独预览并确认准备原生文件]
  D --> E[生成网格 / checkMesh<br/>2544 cells]
  E --> F[simpleFoam<br/>最多 50 次迭代启动检查]
  E --> G[修改步高或 Cell counts]
  G --> H[保存后标记旧网格过期]
  H --> D
```

验收：边界场默认折叠，展开后才显示编辑行。
Mesh Method、Controls、Quality、Validation 分别展示对应内容，并只选中一个树节点。
修改 Cell counts、切换到 Quality、再返回，草稿保持。
速度/输出设置修改与几何修改应遵循原有不同的网格失效规则。
定常控制使用迭代次数；不能显示为物理秒数。

## 受热空气箱：热物性、浮力与压力单位

配置：[heated-air-box/configuration.json](heated-air-box/configuration.json)。
封闭域 0.6 × 0.4 × 0.5 m，10 × 4 × 4 个单元；初始温度 293 K，
底面 323 K，其余壁面绝热。使用理想气体和层流模型，初始压力 101325 Pa。

```mermaid
flowchart LR
  A[打开热浮力箱] --> B[Physics / Phase<br/>理想气体 / 热物性]
  B --> C[Boundary zmin<br/>323 K 固温壁面]
  C --> D[Initial Conditions<br/>293 K / 101325 Pa]
  D --> E[Save 保存设置<br/>单独预览并确认准备原生文件]
  E --> F[生成网格 / checkMesh<br/>160 cells]
  F --> G[buoyantPimpleFoam<br/>2 个时间步启动检查]
```

验收：区分本例的 Pa 与前两例的运动学压力；温度为 K。
未实现的模型专用表单应继续提供文件入口，不能因为缺少界面适配就断言模型不可运行。

## 可重复的原生冒烟检查

在有后端依赖的 Python 3.11+ 环境中编译到一个尚不存在的目录：

```sh
python scripts/verify_properties_examples.py --output /tmp/ofw-properties-review-new
```

把整个输出目录复制到有 OpenFOAM v2206 的 Linux 主机，然后显式执行：

```sh
python scripts/verify_properties_examples.py --verify-compiled \
  --output /tmp/ofw-properties-review-new \
  --bashrc /path/to/OpenFOAM-v2206/etc/bashrc
```

每个命令有 120 s 时限；只操作带本次编译清单的新副本，保留输入哈希与各阶段日志。
`acceptance-results.json` 分别记录网格、严格 checkMesh 和求解启动结果。
这些小网格与短时运行不构成收敛、再附着长度、传热系数或其他定量 CFD 验证。

2026-10-26：三个配置均已在 测试主机 的 stock v2206 上通过上述检查，
生成单元数分别为 576、2544、160，编译输入保持不变。
参考主机 中的对应浏览器算例保持独立的已保存设置状态。
2026-10-26 后续核查发现该主机已安装 stock v2306 与 v2606 rc2，但尚未接入
Workbench 的版本化 profile；这更正了早先“未安装”的判断。
不能把 测试主机 上的原生冒烟结果当作 参考主机 中已执行任务的状态。
