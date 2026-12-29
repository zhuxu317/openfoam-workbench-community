# Geometry 0.11.4 验收流程与证据

2026-10-27。本轮使用独立算例和隔离浏览器；运行入口采用与 Git 发布记录在最终整合阶段核对。
查看、建模草稿、采用修订、生成网格、求解各自拥有独立状态。只有用户声明的量才进入设计变量列表。

## 流程一：圆角带孔板，验收参数化建模

```mermaid
flowchart LR
  A[新建或载入一个 Case] --> B[独立标签页 Geometry Studio]
  B --> C[Load example: Filleted bracket]
  C --> D[build123d 构造源 + 声明尺寸]
  D --> E[长度 40 改为 60 mm · Recompute]
  E --> F[检查真实形状差异和面分组]
  F --> G[Commit 不可变修订]
  G --> H[明确采用到 Workbench]
  H --> I[Geometry 树显示实际 body]
```

1. 在 Studio 选择 **Filleted bracket**，展开 Parameters；能看到构造源和长度、宽度、厚度、圆角半径、孔半径。
2. 把长度从40改为60mm，Recompute。真实内核验证了长度增加20mm、体积增加2000mm³；源代码保持不变。
3. 改尺寸后，切换零件或直接 Commit 会提示先 Recompute/Reset，未应用的编辑不会消失。
4. Commit后仍属于独立修订；采用后 Workbench 重新读取。其他标签页若有本地草稿，应保留输入并提示复核。
5. Workbench设计变量默认仍为空。声明设计变量与修改 CAD 的尺寸是两个动作；本轮不自动运行参数扫描。

原生验收还覆盖 BuildPart 圆角、多体阵列以及对导入 CAD 的受控修改。
源语言为 `build123d-safe-v1`：解释有限的 CAD/数学语句，不执行任意Python，
不提供文件/进程接口；在独立工作器中设定资源预算。未使用的声明参数会被拒绝。

## 流程二：现成 STEP 与旧几何迁移

```mermaid
flowchart TD
  A[现成 STEP / BREP / IGES] --> B[Append geometry · 原资产留存]
  L[旧 Case 的保存几何] --> M[选择当前 CAD 导出或保存曲面]
  M --> N[按精确文件哈希复制到草稿]
  N --> B
  B --> C[检查 body / CAD 面 / 单位 / 位置]
  C --> D[Clean 或参数/布尔编辑]
  D --> E{旧面分组能否唯一匹配}
  E -->|可以| F[保留验证过的归属]
  E -->|不能| G[明确重绑或丢弃]
  F --> H[比较并提交]
  G --> H
  H --> I[采用后刷新 Workbench]
```

- STEP按文件编码单位读取，并保留已验证的名称、多实体位置和嵌套装配位置；不恢复原软件的建模历史。
- **Saved legacy geometry**区分当前 CAD 导出、原始 CAD 源、保存的 body 曲面。
  旧 FreeCAD BREP导出使用mm，显示STL使用m；实际BRep复制测试核对了60mm模型迁移后为0.06m。
- 原始文件保留。旧参数历史、旧语义和三角片编号不会被默认为新 CAD 面身份。
- Clean CAD仅去除冗余分割；三角资产只支持检查与位置变换，不能冒充可布尔修复的实体。
- 原Workbench的OpenSCAD建模页、FreeCAD编辑控件、导入弹窗和对应浏览器客户端已移除。
  旧数据及视图读取仍保留；新的导入从 Case 的 Studio 发起。没有 Case 时先新建或选择一个。

独立32零件STEP显示基准：132面、25,264个三角片。
完整preview.json为2,054,835字节；轻索引76,451字节，减少96.28%；GLB为522,608字节；
Workbench二进制body显示STL合计1,265,888字节。原生命名ASCII surface.stl为5,799,977字节。
三次内核重建为5.9195/5.6168/5.7932秒。此数据不代表整应用FPS、HTTP耗时或内存。
复现：CAD Python运行 `tests/native_geometry_fixture.py --benchmark`。

## 流程三：方柱外流场，验收真实网格与恢复

```mermaid
flowchart TD
  A[采用一个1m方柱] --> B[Mesh · 明确选择作为障碍物的 body]
  B --> C[审核米制域、流体点、网格数、贴合和上限]
  C --> D[预览独立原生字典]
  D --> E[用户明确 Generate and check]
  E --> F[独立Case: blockMesh / snappyHexMesh]
  F --> G[checkMesh 全几何与拓扑检查]
  G -->|通过| H[原子发布 polyMesh · 留存上一份]
  G -->|失败| X[保留当前已接受网格和失败日志]
  H --> I[真实原生VTP边界显示与质量证据]
  I --> J[边界字段及求解器另行复核]
```

原生成功例是与背景网格对齐的方柱：域`(-2 -2 -2)`到`(4 3 3)`m，
背景`24×20×20`，外部流体点`(-1 -1 -1)`，局部refinement0、snap=false。
它通过了 `checkMesh -allGeometry -allTopology`；这是明确的笛卡尔近似验证，
不能据此声称曲面贴合、任意局部细化或真实流动已验证。

实际执行环境为 **stock OpenCFD2306**，单CPU；没有运行求解器、层网格或多区域耦合。
之前的圆柱和细化方柱因严格凹单元检查失败而未发布；未放宽质量检查来让它们通过。

验收包含：预览不运行网格；同一启动请求重试不重复生成；二次发布保留旧网格；
构建失败及写入发布记录失败都恢复/保留当前网格；篡改mesh、几何或原生构建输入使证据过期。
运行期间Case输入变化会阻止发布；发布后仅修改边界场或求解控制不会要求重建相同几何网格。
刷新或切换Case不会把旧任务回包套到新Case上；完成网格后的读取复用CaseLoader草稿保护。

原生网格浏览器检查消费真实生成的VTP文件，确认显示不会启动新任务。
显示的是polyMesh边界面及边线，未提供全部体单元的交互切片。
只有blockMeshDict的旧算例仍使用Mesh视图；浏览不自动生成替代几何或网格。

## 标注与 AI 操作验收

在YACV中选面，截图后用Konva圈画、箭头和编号说明。导出JSON应保留原图、标记、
备注、相机、Case/document/session/version和显式选中的body/face。
导入同Case的自包含JSON后应继续编辑；截图坐标不是CAD拓扑选择。
显式保存后，AI可按准确annotation ID读取原始/标记PNG和上下文；MCP返回原生图像块。
没有自动发送聊天消息。工作器与插件的建模命令共用preview/confirm和版本检查，
Commit与采用独立。新命名工具需要重载插件；已有工作区授权保留。
