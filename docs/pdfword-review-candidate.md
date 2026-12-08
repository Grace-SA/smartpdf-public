# PDF to Word 受限评审候选

状态：Ready for limited review。2026-11-17 根据用户授权，争取 48 小时内交付可评审候选。交付对象是本地可运行的受限测试版、真实输出和完整证据；不表示通用上线、产品验收通过或部署授权。基线为开发分支提交 `7de3e87`，继续使用 Stirling Office Convert、原生结构重建和现有 OCR 的混合路由。

## 本轮范围与完成标准

优先评审简单正文、规则表格及清晰扫描件。复杂跨页/嵌套表格、手写、低质量扫描、公式密集页面仍不承诺可靠转换；这些样本继续留在固定 139 份全量测试中，不从失败或准确率分母移除。限制的是候选的支持承诺，不是通过修改输入清单制造更高成功率。

当前重点是具有完整表头、多个稳定数字列与文字列的无边框登记表。利用 PDF 原生字符和坐标，不让 OCR 重新猜测本来可读取的数字；在多页同类文档中也按页保留原生路线。缺值、列重叠、跨列、歧义表头和没有完整表头的并列编号列表仍交给原有逻辑，不扩大复杂表格承诺。本轮不更换模型、不引入新付费服务、不提高现有 600 秒工作预算。

候选必须完整重跑原有 139 份，保留源文件哈希和整份处理；原有 103 份生成结果不得退化。固定 3 份文字参考和 12 份表格参考保持不变；逐项报告结构匹配、文字一致率、实际 Word 与版式问题。登记表开发诊断的单项收益不替代冻结后的全量结果，也不是独立保留集的通用准确率。

所有生成结果必须完成实际 Microsoft Word 打开、编辑、回存、重开、导出及结构保留检查；渲染变化逐一核对或精确匹配已审阅图像。真实网页上传、转换、下载、删除复位必须使用当前源码，验证候选说明在窄屏和结果页保持可见。累计单元、集成、边界、Chromium/WebKit 回归与既有功能独立输出验证均须通过，跳过和环境缺口单列。

## 技术与交互复核

沿用现有上传—处理—下载—下一任务流程及已有竞品研究，不新增参数面板或要求用户选择引擎。参考 [Camelot 官方解析说明](https://camelot-py.readthedocs.io/en/latest/user/how-it-works.html) 中使用重复行列对齐及独立表头定位的思路；本轮在已有 pdfplumber 词坐标上实现保守适配，没有引入 Camelot 依赖。此前独立 Camelot 诊断存在正文假表格，不能直接扩大默认路由。

设计自查：单独的纵向对齐不足以证明表格；要求至少四个连续数据行、四至三十二列、至少两个数字列、稳定列对齐和完整表头。明确的双层表头必须具有重复基线，单行标题位于两层之间才建立跨行单元格。全部文字从原生词获取，不补造数据。新增反例覆盖并列编号列表、缺值、错位、重叠和歧义表头；多页合成输入检查不调用 OCR 且不累积完整页面栅格。

通过 `PDFWORD_REVIEW_CANDIDATE=1` 和现有重建模式显式启用受限评审说明；缺省服务行为不变。启用时，上传前和结果阶段都展示支持范围，完成标题始终要求复核。该标记不是质量检测器，也不会把输出标为准确率验收通过。

## 验收记录

定向登记表诊断的严格网格已匹配 258/258 个参考单元格，实际 Word 编辑回存为一页；仍与原稿存在字体、边框和间距差异。这是开发诊断，不是本轮完整成绩。代码与 UX review 当前由作者自审，不能写成独立评审。

已冻结 52 个转换器文件及 6 个配套文件；转换器清单 SHA-256 为 `5984fc314daba710352f8a67b1ced1d1ca3a60850d8a80efe2cbcaf7dd757d68`。重点 15 个输出的实际 Word 验收通过，27 页与上一轮已审阅结果像素相同；累计回归、真实网页链路和最终 139 份 Word 批次已完成，详见下表。139 份整体准确率仍未知；Linux/CUDA、生产容量及通用版上线尚未验收。所有样本、逐文件记录和渲染仅留本地，GitHub 只保存代码、合成测试和汇总。

## 冻结候选完整结果（2026-11-17）

状态：Ready for limited review，尚未部署或通过通用上线验收。候选相对修复前 `7de3e87` 的同预算整份重跑结果如下；原有 139 份、源哈希和参考答案保持不变。

| 指标                 |              修复前 |            受限候选 |
| -------------------- | ------------------: | ------------------: |
| 生成并通过结构校验   |   103/139（74.10%） |   103/139（74.10%） |
| 拒绝或失败           |                  32 |                  33 |
| 超时                 |                   4 |                   3 |
| 固定 3 份文字参考    |              96.91% |              96.91% |
| 固定 12 份表格单元格 | 1088/2762（39.39%） | 1346/2762（48.73%） |
| 完整表格网格         |                5/12 |                6/12 |
| 实际 Word 兼容批次   |             103/103 |             103/103 |
| 139 份整体准确率     |                未知 |                未知 |

相对修复前没有生成退化。登记表修复前已有正文表格，但双层表头被压成单层，严格网格因形状不同而不匹配；本轮改为原生文字路径，改善表头、列宽和单元格对应。258 个参考单元格及双层表头全部保留，实际 Word 编辑回存后的两行重复表头属性也通过；字体、边框、间距仍不同。固定参考属于开发样本，并非独立保留集，不能把表格参考收益外推为通用准确率。本轮没有修改 OCR 模型、600 秒转换预算或输入拒绝策略；失败类型变化不能当成成功恢复或算法提速。

实际 Word 共 103 次尝试、0 次失败尝试、0 份重试，导出 354 页。其中 353 页与上一完整批次已审阅图片相同，登记表 1 页与本轮已对照原稿审阅的定向输出相同；原有内容、错序、复杂表头和重分页缺陷仍保留，未宣称逐字转录或原稿保真通过。15 份重点输出的 27 页另行通过 Word，23 个 Office Math 对象保留；这不是公式准确率承诺。

累计回归：Python 127 项在主环境及已有 OpenCV 环境覆盖；JavaScript 642 项通过；Chromium/WebKit 656 项通过、4 项既有 WebKit 跳过；实际发布入口配置 2 项通过。既有功能独立检查 75 份、1102 页。构建、类型检查、全仓 lint 通过；本轮修改文件格式通过，全仓格式检查仍有 9 个与基线字节相同的既有告警，未把它写成全仓格式通过。代码和交互 review 均为作者自审，远端 CI 尚未宣称通过。

真实本地网页 5 条上传、转换、下载、删除复位流程通过，结果阶段和窄屏保留受限说明及技术引用；下载的 5 份通过实际 Word、共 53 页。20 页整份约 176.72 秒，30 页派生压力样本约 268.57 秒；本轮压力执行没有超过旧 300 秒上限。派生样本明确排除在固定 139 分母之外；时延是非独占 Mac 的观察值，不代表生产容量。

转换器 52 文件清单 SHA-256：`5984fc314daba710352f8a67b1ced1d1ca3a60850d8a80efe2cbcaf7dd757d68`；另 6 个配套文件一致。全量结果 SHA-256：`3f7a9f6690bf57597df531f04837fc3f5712176010ece5e78adf3bb0d4367273`。原始样本、文件名、逐文件数据、模型和渲染仅留本地。交付为基于已推送开发提交的本地候选，依赖现有 macOS 运行时；Linux/CUDA、生产并发、通用可用性仍未验收。

### Page-level recovery and numbered notes

A multi-page review draft identifies source pages with no validated transcription
in the download and its completion notice. The source-page bookmarks remain in
order. An all-missing document cannot be delivered. On the opt-in scan route a
small coloured margin separated by a clear white band can be kept as original
pixels while the two readers examine the body. Separated column footnotes use
real Word references when the raised numbers, separator rules and definitions
agree, including a continuation below the next column's rule. The affected
page reflows and includes its printed reference for layout comparison.

Mixed-orientation native pages can provide a marked local excerpt from visibly
corroborated upright lines. Where a filled drawing covers prior text, only
lines outside the excluded objects with unchanged rendered pixels are eligible.
In cloud mode, a rejected native page with rotated text or mixed printable
text and images goes directly to the structure readers. The service keeps the
source page order and marks unresolved regions for comparison.

Numbered notes can wrap into source-like Word columns with editable references.
When the remaining artwork consists only of separator rules, the Word page
uses native footnote separators. Multi-page reflow sections on ordinary paper
sizes can include the full-resolution printed reference as an inset on the same
page. Editing or using different fonts may change pagination.

A partial native excerpt uses the source paper size and reading-order paragraph
groups. Matching margins, line height and vertical spacing allow a wrapped line
to join its predecessor. Omitted regions and list items break the group. On the
consented multi-page review path, an unannotated native page may use the strict
prose converter when its printed pixels match the original. The result records
which pages were verified locally.

Multi-column checkbox options in a visual review can become editable Word tables.
Both visual readers must agree on each option and its location, and the printed
page must contain a matching empty square at each position in a regular matrix.
The resulting cells remain marked for review. These symbols can be edited as text.

Reflowed footnotes can retain native Word links when the original raised digit
matches the visual reading at its aligned character offset, and the numbered
callouts and definitions agree in sequence beneath the column separators.
Cross-page continuations without a proven local anchor remain ordinary text.
Ambiguous numbering, including two articles restarting notes on one source
page, can require comparison with the printed original.

Image-only pages with a repeated two-dimensional pattern of printed empty
squares can use the consented section reader directly. The pattern selects
the reader. It does not certify a cell's label, a selected answer, or a
numeric value. Other scans retain the existing recognition routes.
