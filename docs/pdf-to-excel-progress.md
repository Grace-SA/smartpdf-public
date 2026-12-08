# PDF → Excel 开发进度

2026-11-17，按用户新指令整合 main，部署仍未授权。同步 main 的 PPT 更新，保留任务数据保护和浏览器历史写入失败处理；删除已被主流程取代的独立导航 helper，并把“抛出配额异常”和“静默忽略写入”都放入真实浏览器的离开确认测试。整合后本地单元/API 655 项、导航专项 12 项通过；完整累计回归及远端 CI 的最终状态以关联检查记录为准。Excel 引擎 55 个文件与前次完整 200 份测试的冻结版本完全一致，准确性结论和未达标项不变。

前次远端 CI 的容器转换已通过，失败发生在取回 tmpfs 中的合成工作簿。根据 [Docker 官方说明](https://docs.docker.com/reference/cli/docker/container/cp/)，改用容器内 tar 流导出，保留只读、断网、资源限制和独立工作簿验证，不跳过原有检查。下方“不合并 main”的限制属于之前阶段，已由本次用户明确合并指令替代；不部署限制继续有效。

2026-11-17，新工作区本轮验证完成，开发分支为 `development/pdf-to-excel`，目标仓库为 `Grace-SA/smartpdf-public`。只提交和推送开发分支，不合并 main、不部署。界面对照 [iLovePDF](https://www.ilovepdf.com/pdf_to_excel) 的 OCR/工作表选项和 [Smallpdf](https://smallpdf.com/pdf-to-excel) 的扫描件说明，加强文件选择按钮、页码就地校验、工作表布局说明及可访问预览；修正单复数文案，预览不再一律把首行当成表头。桌面及手机尺寸均完成浏览器检查，手机模拟不等于真实设备验收。

接入有原文和实体边框约束的换行拆行、表头单位恢复。首次完整 200 份对比发现一份旋转页退步：转正后的水平线出现浮点尾差，被解析器当作竖线，导致列分隔及整行合并丢失。现仅归正小于 `1e-7` 点的直线端点误差；对仅有表头和单个跨列正文行的完整网格，要求文字、词序完全一致、边界近似且候选唯一，才恢复被错误合并的表头列。新增 20 项针对性测试，不按样本名称或参考答案修改转换结果。

修复后重新跑完固定 **200 份：161 份输出、39 份既定负例拒绝、0 超时**。相同 96 份独立源参考、相同冻结评分器下，第三十三轮完整历史基线 **78 通过 / 18 失败 → 本轮 80 / 16**，没有新增严格差异或新增拒绝；另外 **65 份仍待完整源核验**。这一对比使用完整历史基线，并非上一条 Git 提交，包含此前已整合的改进。首次整批的 79/17 和旋转页 8 处退步记录保留；修复后该样本 8→0，两次整批的 161 个工作簿中，仅该目标的 `xl/` 内容发生变化。

原 67 份上游标注、14,114 个非空单元格使用同一 v2 评分器：原位文字及跨度匹配 **13,246→13,269**，允许空行对齐后的匹配 **13,804→13,827**，原位合并单元格匹配 **236→237 / 271**；表数量仍为 **67/67**。这不是整体准确率或完整视觉保真率。96 份源参考和原 201 份标注文件哈希全部保持不变。此前垂直表头差异 25→3 属于已整合的恢复逻辑，不归因于本轮新加的边线修复。

验证：**393 项 Python（无跳过）、658 项单元/API、Chromium/WebKit 各 30 项专项通过**；全站累计 **632 通过、4 项既有跳过、0 失败**。后端修复后重跑 Python、专项浏览器和完整 200 份；类型检查、Lint、构建、格式及仓库隐私检查通过。4 项累计跳过位于 WebKit 的体积边界和原生离线场景，相应资源边界由 Chromium/核心测试覆盖。测试重新生成的 30 个已跟踪合成 PDF 已恢复原提交版本，本地保留备份；未将真实样本、清单、模型或输出加入 Git。补齐新 Excel 分支的 CI 推送触发，工作流只做测试，没有部署步骤。

独立输出复核：两份表单四页全文顺序、64 个勾选框标签与状态（22 个勾选）均通过；四份重点样本共 13 个打印页面检查无可见截字，打印字符多重集与单元格内容一致；三份修复目标的整批输出与已渲染审查结果的全部工作簿部件一致。颜色、字体、表外标题、点线换行和分页仍有差异；表头外单位保留在注释中，尚未恢复为打印标注。39 份负例中仍有 4 份沿用通用错误分类，因此不能把没有异常进程退出解释为内部完全没有异常。

本轮本地证据保存在 `public-round52`（首次失败与诊断）和 `public-round53`（修复后完整结果）；后者包含可筛选的 200 份前后对比页面及逐份原 PDF/工作簿链接，不发布这些数据。**200 份 100% 的目标尚未达到，不上线。** 下一阶段继续处理剩余复杂多层表头、字形编码和合并跨度问题，并补足 65 份完整源核验，继续分别衡量文字、结构和视觉布局。

下方为迁移前历史记录；旧提交号、旧合并状态和旧轮次不代表当前新工作区状态。

2026-11-16：独立源审查已累计到 **94 份表格参考**。在同一组参考、同一严格评分器下，基线为 40 通过/54 失败，第十五轮 70/24，第二十二轮 73/21，第三十三轮 **77/17**；另外 39 份既定负例、67 份待完整验收。新参考由原 PDF 全页审查和独立文字读取建立，未改动原 201 份标注，也未替换第三十三轮冻结 72 份成绩；这些分数仍只覆盖文字、行列与合并，不等于 200 份完整视觉验收。

合并版本的前一次累计测试进程中断，保留了未完成日志，不能记为通过。已恢复本地转换服务、核验冻结代码哈希并重新执行完整串行回归。四份通用拒绝的异常已定位为三份损坏对象读取错误和一份解析器页数不一致；隔离错误分类修复的 6 项测试、四份实际拒绝均通过，主版本尚未接入。

新增换行候选在 67 份历史识别结果中只改变目标文件，消除该文件 3 项行数/文字错误。7 项定向、380 项完整 Python 测试通过；隔离目录首次缺少测试字体的失败记录保留。八份实际入口转换完成，目标严格差异 3→0，七份控制文件的严格差异数不增加；目标六个工作表已由 LibreOffice 独立打印并逐页查看，无可见截字，打印字符多重集无缺失。绿色表头、边框及表外正文呈现仍不同于源文件，不能宣称视觉 100%。与纯合并版的逐部件对照、完整 200 份回归和接入仍未完成。所有候选继续隔离，不上线。

另一个隔离候选利用连续分隔线、原文中唯一的表外单位及逐格一致的表体，恢复被单位污染的截断表头。6 项定向、379 项完整 Python 测试通过；67 份缓存筛查只改变一份，八份实际入口无新增严格差异，目标 1→0。独立打印没有截字，百分比单位保留在原文注释中；它没有恢复为打印表格上的单位标注，仍保留为视觉差异。合并版本重新执行的全站累计回归已完成 **632 通过、4 既有跳过**；专项浏览器及全 200 份转换继续。

本地第三十三轮检查点已保存为 `e54c56b`，但首次推送因远端 Excel 分支已有更新而被 Git 拒绝，**尚未推送该提交**。现已保留双方历史，整合远端 `72c0cb9`；合并仍未提交。初次表头冲突测试的 5 个失败及真实扫描脚注错误已保留并修复，373 项整合 Python 全部通过。新的单元/API、全站累计、浏览器与固定 200 份验证正在重新执行，不能沿用第三十三轮成绩证明合并版本通过。后续编码修复仍隔离，不混入合并版；不合并 main、不上线。

第三十三轮固定 200 份已完成：**161 输出、39 既定负例拒绝、0 超时/异常进程退出**。同一冻结 72 份源参考由第二十二轮 59 通过/13 失败改善为 **63/9**，另有 89 份待完整源审查；这些是文字、行列和合并检查，不代表完整视觉保真。285 项整合 Python、658 项单元/API、Chromium/WebKit 各 30 项、类型/Lint/构建通过，累计回归 **632 通过、4 既有跳过、0 失败**。两份表单四页全文顺序和 64 个勾选标签/状态通过。七份重点整批输出与已独立打印复核的全部工作簿部件一致，原 201 份标注未改。此前 OCR 失败这轮完成，但原失败保留且原因未确定。通用 Python 异常目前仍归入拒绝退出码，不能据此宣称没有内部异常，四份已有负例需继续诊断。目标未达到，不上线。

后续源参考已独立扩充到 83 份，未混入第三十三轮冻结组；新增发现一个连字词内空格错误和两个行末连字符后的多余空格。并排表、带标题网格两个修复的组合候选通过 298 项隔离 Python，八份实际输出与各自已审查候选的全部工作簿部件一致，仍未接入主引擎。新的连字候选通过 301 项隔离 Python，200 份源适用范围扫描只改变一份，但真实入口仍有原文字错误，明确记为未修复，继续排查。

第二十二轮完整批测为 **160 输出、39 预期拒绝、1 新增 OCR 转换失败、0 超时**，仍未通过全量回归。原始报告将该异常记在 40 次拒绝中，但它不是已接受负例。相同冻结 66 份源参考由第二十轮 54 通过/12 失败变为 **55/11**，另有 95 份待完整源审查。252 项整合 Python、658 项单元/API、Chromium/WebKit 各 30 项、类型/Lint/构建通过；完整累计回归串行 **632 通过、4 既有跳过、0 失败**（18.3 分钟）。此前两次并发完整回归和 9 次针对性复测均留证。新增 OCR 失败在新版→旧版→新版三次诊断中均成功、所有工作簿部件一致，原因仍未确定，不能用复测覆盖原失败。后续批测已补齐退出码、标准输出和错误日志，新增 5 项协议测试及实际批测冒烟通过。

本轮固定 66 份源参考；另有 6 份新完成源审查，隔离保存。新增组中现有输出 4 份文字/结构通过，2 份发现漏列、串行错误。阿拉伯语词序与末尾空白行候选分别通过 259、258 项完整隔离 Python 和真实入口复测；混合文字的打印阅读方向仍需显式修复。密集网格、小字号/标准字体别名及叠印空白组合候选通过 263 项完整隔离 Python，真实入口消除 449 处结构差异，8 份控制文件全部工作簿部件不变；新增的词间空格独立核验通过。200 份源适用范围扫描只有该密集表受到新增网格/空白规则影响，16 份无法完成源扫描的文件均为此前已审查负例，未重新归类。新增参考的源核对仅比较非空白字形，误保留了解析器插入的词内空格；严格评分器本身保留词界，无须修改。已按原图和独立读取结果修正参考并保留旧记录；目标未达到，不上线。

历史完整批测（第二十轮）：固定 200 份为 **160 输出、39 正确拒绝、1 超时**，不能判为回归通过。相同冻结 61 份源参考由第十五轮 51 通过/10 失败改善至 **53/8**；100 份仍待完整源审查。67 份原标注的原位置文字/跨度增加 189、保序对齐增加 7、合并增加 4，无逐份核心评分下降；这不能抵消另一样本新增的 180 秒超时。两份表单的四页全文顺序及 64 个标签/勾选状态通过。240 项 Python、Chromium/WebKit 各 30 项通过；本轮未重新运行单元/API 与全站累计套件，最近实际通过记录来自第十五轮。观察到同机负载升高，正在按相同预算做旧版/新版性能对照，尚未确定原因。新修复与超时证据均保留，目标未达到、不上线。

历史完整批测（第十五轮）：固定 200 份仍为 **161 输出、39 正确拒绝、0 超时/未处理错误**。统一冻结 61 份源参考中，第十四轮 49 通过/12 失败，第十五轮 **51/10**；另有 100 份待完整源审查。67 份原标注的核心逐格指标无下降，原位置文字/跨度增 51、保序对齐增 20、合并增 5。两份表单全文顺序与 64 个标签/勾选状态再次通过。230 项 Python、658 项单元/API、Chromium/WebKit 各 30 项及类型/Lint/构建通过；全站累计回归首次漏带评审开关，保留失败后按 CI 相同开关重跑 632 通过、4 既有跳过、0 失败或 flaky。八份重点输出与独立渲染的十页工作簿在所有 `xl/` 部件上完全一致。源复核仍发现标题混入数据、分类行压缩、跨列文字归属和语义底纹丢失，目标未达到，不上线。断边合并、跨列重排保护、分类行修复已通过 240 项隔离 Python 和六份实际入口复测，并接入后续候选；新的整批验证待完成，不计入本轮评分。最近已推送的是第十四轮 `cb09ebf`，其 CI 因 GitHub 付款/额度在步骤开始前受阻。

历史完整结果（第十四轮）：固定 200 份重跑为 **161 输出、39 正确拒绝、0 超时/未处理错误**。同组 57 份源参考从第十三轮 45 通过/12 失败改善至 **49/8**，另有 104 份待完整源审查；后续冻结的 59 份组为 49/10、102 份待审查。67 份原标注的核心逐格指标无下降，161 份共同输出只有四份内容或合并变化，均与已核验修复对应。216 项 Python、Chromium/WebKit 各 30 项通过；五份完整批测输出与七页已独立渲染复核的重点文件在全部工作簿内容/样式部分完全一致。两份表单全文顺序、64 个勾选标签/状态再次通过。目标未达到，不上线。方向与阅读顺序候选仍隔离，源参考继续扩充至 61 份，不能混入本轮冻结评分。第十三轮检查点 `9f43565` 已推送 Excel 分支；该提交 GitHub CI 因账号付款/额度在步骤开始前受阻。

当前接入候选（第十三轮）：固定 200 份已完整重跑，161 输出、39 正确拒绝、0 超时/未处理错误。同组 46 份逐格参考由第十一轮 35 通过/11 失败提高到 40/6；后续独立扩充的 55 份组为 44/11，另有 106 份待完整源审查。203 项 Python、658 项单元/API、类型、Lint、格式、构建及隐私检查通过；Chromium 专项 30 项通过，WebKit 初次 29 通过/1 超时、针对该项三次复现 1 通过/2 超时，结束全站回归后完整重跑 30 项通过，原断言与时限不变。累计回归 632 通过、4 项既有跳过、0 失败或 flaky。两份表单的全文顺序、64 个勾选标签/状态核对通过。独立渲染仍发现长段落截字，目标未达到，不上线。后续隔离候选已完成五份真实入口复测，逐格内容/合并全部通过，消除 14 处已有差异；打印检查和广泛回归继续，不混入第十三轮结果。

历史完整结果（第十一轮，2026-11-13）：第十一轮固定 200 份为 **161 输出、39 拒绝、0 超时、0 未处理错误**。190 项 Python、658 项单元/API、类型/代码检查及构建通过，Chromium/WebKit 专项各 30 项通过；累计回归 632 项通过、4 项既有跳过、0 失败或 flaky。冻结 30 份源参考为 27 通过、3 失败；扩充的统一 42 份参考为 34 通过、8 失败，另有 39 份负例通过、119 份待完整审查。发现价格区间空格回归，正在修复；后续隔离原型已恢复分组报告结构，三份实际入口定向输出严格核对通过，但最长耗时 169.591 秒，尚接近上限。目标未达到，继续自托管优化，不上线。

已验证检查点：第九轮固定 200 份为 **158 输出、42 拒绝、0 超时、0 未处理错误**。相比第七轮新增 1 份输出，67 份原标注的核心文字/跨度指标无下降；157 份共同输出仅 3 份存在经源核对的文字或合并变化，上一轮误删空格问题未再出现。固定 25 份人工参考中 24 份表格内容/结构通过、1 份失败；另有 39 份负例通过、136 份待完整源审查。115 项 Python、658 项单元/API、类型/代码/格式检查及构建通过；Chromium/WebKit 专项各 26 项通过，累计回归 632 项通过、4 项既有跳过、0 失败或 flaky。目标尚未达到，继续自托管优化，不上线。详情见[验证报告](pdf-to-excel-report.md)。

用户新增确认：两份问答/勾选表单也要保留字段、正文和勾选状态，已接入第十轮候选，不计为无表负例。

## 固定 200 份逐份验收目标（进行中）

- 用户要求继续优化到每份都达到可核验的验收标准，保持自托管、先不上线。**目标尚未达到**；不得把生成文件或宽松召回当作 100% 准确。
- 冻结 `0a0fa02` 的 200 份输出作为本次基线。第一轮完整重跑仍为 149 份输出、51 份拒绝，没有新增拒绝或超时。相同 67 份标注、14,114 个非空单元格、同一 v2 评估器：原位置文字与跨度匹配 11,584 → 12,445；保序行对齐后 13,408 → 13,619；合并单元格匹配 182/271 → 213/271；文字多重集交集 13,690 → 13,872。没有逐份原位置或行对齐指标下降。
- 本轮改善包括：将模型误压缩的多条数值记录按原始字形行位置拆开；仅在可见边界、完整文字和跨度一致时恢复合并；剔除背景填色的不可见边缘；从唯一完整原文行恢复标点。独立数字、姓名或已有合并不会被随意拼接。
- 逐份审查记录与公开样本都留在仓库外。已独立确认 39 份负例（真实密码保护、损坏、无表格）；这些计为负例处理，不计为成功转换。其余尚未完成逐格标注的文档仍待验收，不能由旧输出自动生成真值。
- 第二轮完整 200 份回归已恢复 3 份误拒绝：空用户密码 PDF、巨大 MediaBox 内正常 CropBox、纯数字无表头并排表。输出 149 → 152，无新增拒绝、超时或核心指标下降。纯数字样本已独立核对两张表的行列及全部 132 个值；真正需要密码的两份仍拒绝。
- 第三、四轮完整回归已完成，200 份中 154 份输出、46 份拒绝，无新增拒绝或超时：增加竖排表头、框线外行名及独立合计恢复；只在原文字符总量完全一致且主框线闭合时启用。独立渲染已发现并修复“虽然生成文件但仍错列”的入口问题。扫描页增加现有本地 RapidOCR 与 TableFormer 组合，并以严格 OCR 对齐恢复模型未检出的表格；30 项完整黄金测试通过。公开扫描样本仍有漏空格问题，不判为完全准确。
- 新增逐份验收器，明确区分表格通过、负例通过、失败和未审查。核对来源与输出哈希，检查文字、内部空格、行列、合并及额外工作表；旧 v2 评分保持不变。补充标注由原文审查产生，不使用旧输出作为真值，也不进入生产引擎。
- 第四轮本地单元/API 658 项、真实黄金转换 30 项、结构 21 项、行恢复 7 项、框线/方向 5 项及两套评估器各 6 项通过；Chromium/WebKit 专项各 26 项通过。累计回归首轮有 3 项 WebKit 超时，隔离各重复三次全部通过；随后完整重跑 632 项通过、4 项既有跳过、0 失败、0 flaky（8.7 分钟）。GitHub CI 的账号计费阻塞仍未解决，不宣称 Linux/容器已通过。

- 已验证的第四轮保存为 `a784867`，经用户明确授权后推送至 GitHub Excel 功能分支，保持草稿 PR、不合并 main、不上线。该提交 CI 仍因账号付款/额度问题未启动任何步骤。
- 第五轮完整 200 份仍为 154 输出、46 拒绝；原位置文字/跨度 12,477，保序对齐 13,658，合并 214/271，文字多重集 13,913。无新增拒绝、超时或核心逐份下降。修复截断词、带下划线的跨列标题和旋转账单货币符号；账单四表的 8 个符号已独立核对。
- 第六轮完整 200 份为 154 输出、46 拒绝：新增卡片网格恢复，但另一份 17 表文档因识别未完整完成而被拒绝（169.571 秒）；不能记为无回归。单独重跑生成 17 表、166.804 秒，仍接近服务上限，保留两次证据并继续排查。67 份核心逐格指标与第五轮一致，无逐份下降；新增严格参考审查为 6 份表格通过、39 份负例通过、1 份表格失败、154 份待审查，远未达到 200 份全通过。
- 第六轮修复重复字段卡片外网格、混合字号阅读顺序、经像素间隙及两次识别确认的扫描空格，以及稀疏空白格边框。30 项真实转换、658 项单元/API、专项结构测试及 Chromium/WebKit 各 26 项通过；完整累计回归首轮 588 通过、4 失败、4 既有跳过、40 未执行，并达到总时限；4 个失败用例隔离各三次全部通过，完整重跑仍待完成。独立 LibreOffice 渲染已核对卡片、扫描表及账单首页，未做全部输出的完整视觉验收。新增源审查参考均保存在仓库外，目标仍未达到。

## 自托管准确性优化（2026-11-12）

- 已完成本轮转换引擎改进：复杂框线漏表补充、原文字形保留、误并表拆分、多层合并表头、裁切页与非零/负原点修复。
- 同一 200 份样本，冻结旧输出并统一用 v2 评估：有效输出 143 → 149，无新增拒绝、超时或未处理错误；67 份标注样本的对齐文字/跨度召回 87.0% → 95.0%，合并召回 54.6% → 67.2%。没有逐文件核心召回下降。
- 最终真实黄金测试 26、结构测试 16、评估器测试 6、Chromium/WebKit 各 26 项通过；全量单元/API 658 项通过；累计回归 632 项通过、4 项既有跳过。独立渲染及选定文字/合并核验通过。
- 输出率、表格数量一致率及召回均不等于整体准确率。剩余漏项、复杂合并、无框线及低质量扫描限制已写入[验证报告](pdf-to-excel-report.md)；本轮语料用于优化，不是独立留出测试集。
- 保持草稿 PR #14、功能分支与生产开关关闭。**按要求先不上线，也未合并 main。** 上一提交 CI 因 GitHub 账号计费阻塞；本轮提交状态记录在 PR 与本地证据索引，Linux/容器未实际执行前不算通过。
- 下一步需扩充独立业务样本和逐格标注，继续验证剩余复杂结构；发布前还需通过对应提交 CI、容器、真实设备与容量验收。

## PDF → Excel（2026-11-11）

- 范围已确认，PDF → PPT 属于另一个任务。独立 checkout，基线 `8f2e8bb`，未改动原工作区。
- 竞品调研、自托管技术评估、产品交互、转换服务、前端流程、单元/集成/专项浏览器测试及 200 份公开样本批测已完成。
- 用户已确认继续自托管、优先改善准确性。依据公开标注测试，将原规则主引擎升级为离线 Docling/Heron + TableFormer，并保留原文和经过交叉核对的框线结构。
- 当前阶段：**代码审查候选；复杂文档保真与生产环境仍需验收**。生产开关关闭，最终指标见验证报告，不能把输出率当准确率。
- 已推送独立分支并创建[草稿 PR #14](https://github.com/Grace-SA/smartpdf/pull/14)。GitHub Actions 因账号付款/支出额度问题未启动任何步骤；Linux CI 和容器冒烟尚未验证，需恢复额度后重跑。
- [设计与调研](pdf-to-excel-design.md)；[验证结果与剩余工作](pdf-to-excel-report.md)；[运行方式](../server/pdf-to-excel/README.md)。
- 生产开关关闭；无生产发布、无发布 tag、未合并 main。下一步先解决检测质量，不能以自动化测试数量代替转换保真验收。

## Ordinary table release profile

Set `PDF_EXCEL_RELEASE_PROFILE=ordinary` on the Excel service to process each selected page locally. The published profile accepts one upright, unmerged, fully ruled native table per page, with single-line cells and at most one heading and footer. Blank cells, identifier spelling and formula-like literals are preserved. A disputed page blocks the complete selection. The service never offers cloud recognition in this profile.

The ordinary reader independently compares cell geometry, extraction, printed glyphs and original page rendering. For systems exporting subset fonts without independent Unicode glyph labels, the operator can generate a read-only index with `scripts/pdf-to-excel/font-signatures.py` and set `PDF_EXCEL_GLYPH_INDEX` to its mounted path. The index contains only character codes and outline digests. A missing font match requests review. Cloud-assisted scans remain a separate opt-in experiment.

The independent acceptance set includes a publisher's PDF paired with its original editable table, multiple PDF writers, actual Excel PDF export, complete workbook content/type checks and desktop Excel save/reopen. The local source inventory and customer documents stay outside the repository.

For path-only procedural fonts, `PDF_EXCEL_TYPE3_INDEX` selects a second operator-controlled index of printable glyph digests. Approval requires an exact match of the font matrix and self-contained path bytes. Generate these indices from independently labeled trusted specimens. Both mount points and their SHA-256 digests belong in the release record. Font files and rendered source pages are excluded from the public repository.

### Complex tables and consented recognition

The extended profile first runs the source-verified native converter. A selected file can then yield a review workbook with native editable cells, including merged and rotated labels. The workbook and download are marked for review. Omitted pages are listed. Cells where visual readings disagree or where printed marks remain unresolved carry comments.

Cloud recognition is off until the uploader chooses it for the current file. The isolated converter sends displayed table crops, or selected page images when it cannot locate a table, over a restricted Unix socket. The broker alone has Responses access. Two independent visual readings are compared. Matching readings remain subject to source and cell-boundary errors. The broker uses store=false, reserves a bounded charge before each model call and retains uncertain reservations. A credit or billing stop blocks further requests. It keeps aggregate billing records including model and units, without keeping uploads or responses. Native conversion remains available on a provider interruption. Production and testing use separate durable spending ledgers.

The previous ordinary-only release remains available for rollback. Qualification includes complex vertical headers, financial literals, image-bearing and scanned tables, masked content, leading zeros, actual Excel edit/save/reopen, and a separate count for review, omission and rejection.

When the first detected grid covers only part of a page, the consented worker uses the local layout model to locate complete tables. Both visual readers receive displayed crops. Source glyph coverage and row and column positions must independently support their output. An invisible overprinted vertical run is excluded from the local reading and its neighbouring headers are marked for review. On a provider credit stop, the job explains the AI allowance and whether any local tables could be recovered.

The optional Excel numbers setting applies only to source-checked quantity and amount columns. Long IDs, leading zeros, ambiguous decimals and dates, and cells awaiting individual review stay as literal text. Existing requests preserve the original all-text behaviour.
