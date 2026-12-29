# Konva 截图标注（2026-10-27）

截图标注使用 [KonvaAnnotator.vue](../../frontend/src/components/KonvaAnnotator.vue)，旧的
`ScreenshotAnnotator.vue` 已删除。Konva 10.9.0 固定在前端锁文件中，仅在打开标注时按需加载。
主界面的入口保持为 **Display → screenshot + AI**。

## 职责与坐标

Three.js / VTK 负责获取实际三维画面；Konva 负责截图底图、图形节点、命中检测、变换控件和合成图导出。
Konva 不负责从其他 WebGL canvas 或 iframe 中直接截取三维场景。
Studio/YACV桥接现已在0.11.4隔离开发中接通，尚未部署到生产0.11.2；详见
[几何验收记录](GEOMETRY_0114_ACCEPTANCE.md)。通过model-viewer公开的相机、材质、截图和加载接口，
不查询shadow DOM；Studio的二维圈线与明确选中的CAD面ID分别记录，不把圈线反推为三维实体。

图形存储在原始图片像素坐标中，Stage 根据可用空间缩放。导出时恢复原始分辨率，
不把窗口尺寸或设备像素比当作工程长度。提交给现有拾取器的点经过图形自身变换后归一化，
所以拖动、缩放、旋转不会沿用修改前的屏幕位置。

背景、标记、编号、选择控件分别位于独立 Layer。导出隐藏选择控件，保留编号；
原始截图单独保留。图元使用 Konva Line / Arrow / Ellipse / Rect，
选择与变换使用 Transformer，不再维护自绘路径和箭头轮廓。

## 用户操作

- 自由笔、直线、箭头、圆/椭圆、矩形；颜色和线宽控制后续绘制。
- Select 可选择、拖动、缩放、旋转标记；侧栏编辑单条或分组备注。
- Erase 删除命中的整条标记，避免图片擦掉但结构化数据仍指向旧区域。
- Undo / Redo 恢复图形、变换和备注；Ctrl+Z / Ctrl+Shift+Z 在标注内生效，不触发工作流撤销。
- 关闭或重新截图释放 Stage、ResizeObserver 与键盘监听。异步图片加载有代次检查。

## 对外数据

用户明确点击 Prepare 后，组件返回：

| 字段 | 内容 |
| --- | --- |
| image_data_url | Konva 导出的带编号 PNG |
| original_image_data_url | 原始视图截图 |
| annotation_document | schema_version、renderer、原图尺寸、Konva 图元描述、完整点列和分组/备注 |
| annotations | 有编号的归一化采样点与备注，及当前 viewer 能可靠反查的位置 |
| camera / geometry_context / case_path | 截图时的相机、来源、视图、输入修订和 Case 范围 |

Viewport 冻结截图时的上下文；Case 代次变化关闭旧编辑器。
视图或相机变化后，标记仍可作为二维图示使用，但不再用当前画面反查旧截图位置。
Workbench 保留完整返回值，在外部聊天提示中提供带标记 PNG、原图和可编辑 JSON 下载。
Workbench的JSON下载与图片分开；Studio当前提供自包含JSON包，包含原图和标记图，便于手动附加。
两种入口均保留完整标记文档。0.11.4开发源已提供Studio的Open annotation，
可重新打开同Case的自包含PNG/JSON包。原始全局意图在annotation_document.intent中保存，
重开不会把已生成的Mark备注再次混入全局意图。旧文件仍保留原user_intent内容。

用户可手动下载附加，或显式选择Save annotation for AI，将去重PNG与轻量JSON存入原Case。
保存校验捕获Case、document、session/version、明确的body/face选择及图像尺寸；
相同ID/内容可重试，不同内容不能覆盖已有记录。工作区插件按Case和明确标注ID读取，
输出原图和标记图的原生MCP image块及可编辑上下文。
这些开发功能尚未安装发布；不自动发送聊天、不调用后台模型，也不改仿真输入或运行求解。
外部JSON重新导入只允许已知Konva图元/属性与有界坐标，拒绝图片/容器/绘制函数及外部图片URL。
图片与圈线表达意图，不能自动证明 CAD 面身份、三维方向或真实尺寸。

## 验证

`frontend/tests/konva-annotation-ui.spec.js` 使用真实 Konva 与 Chromium，检查多种图形、
原分辨率导出及像素、变换后的坐标、分组、擦除、撤销重做和异步关闭/失败清理。
`viewport-compact.spec.js` 覆盖真实 Three.js 截图、拾取上下文与 Case 代次切换；
教程测试覆盖 Mesh / Results 标注数据，不启动模型或修改 Case。

官方接口参考：[图片导出](https://konvajs.org/docs/data_and_serialization/High-Quality-Export.html)、
[变换控件](https://konvajs.org/docs/vue/Transformer.html)。
