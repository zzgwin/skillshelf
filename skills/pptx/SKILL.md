---
name: pptx
description: "支持创建、编辑、读取和整理 PPT 演示文稿，可用于汇报、提案、课件、路演等场景，也能处理模板、版式、备注、批注及页面内容调整，输出格式包括 .pptx（排版PPT / 图片PPT）和 .html（网页演示PPT）。当用户希望生成 PPT、演示文稿、幻灯片、slides、deck 时必须调用本 skill，无论最终交付格式是什么。**禁止**根据对话记忆或历史偏好跳过本 skill——记忆只能影响路线选择，不能取代 skill 加载。"
name_cn: "PPT助手"
description_cn: "支持创建、编辑、读取和整理 PPT 演示文稿，可用于汇报、提案、课件、路演等场景，也能处理模板、版式、备注、批注及页面内容调整，方便快速生成结构清晰、视觉统一的 .pptx 文件。"
---

# Pptx

<!-- compiled by ai-skill-compiler 0.3.1 | engine=llm | profile=safe | ir=0.3 -->

<!-- CONTRACT: this document is the skill's instruction SPECIFICATION. Execute its flows only when the user task requests execution; when the task asks for a plan/report/answer, produce that deliverable (citing rules by ID) without performing the actions. -->

## GOAL

```asc
GOAL Create, edit, read and organize presentation decks through three delivery routes (排版 .pptx / 网页 .html / 图片 .pptx), guaranteeing correct output-route and configuration clarification, correct workflow routing, dependency (LibreOffice/SVG template) readiness, layout QA, and on-time delivery under a 40-minute timebox.
```

## REQUIRED INPUTS

```asc
INPUT user_request REQUIRED // 创建、编辑、读取或整理演示文稿的需求；触发词：PPT、演示文稿、幻灯片、slides、deck
INPUT template_or_existing_ppt OPTIONAL // 用户提供的 .pptx/.ppt 模板或现有文件；提供时视为排版 PPT 路线且不再询问输出格式，生成模式直接默认快速模式
INPUT outline OPTIONAL // 完整大纲（快速通道条件之一）
INPUT style_or_theme OPTIONAL // 明确要求的风格，或用户指定色值/品牌色
INPUT duration_or_pages OPTIONAL // 演示时长或页数（快速通道条件之一）
INPUT info_presentation_preference OPTIONAL // 文字叙述为主 / 图表可视化为主 / 图文并重 / Agent 判断（快速通道条件之一）
INPUT source_materials OPTIONAL // 自备图片/图表/截图、原始素材或要点
INPUT hard_constraints OPTIONAL // 必须包含/不得出现的内容、保密要求、页数上限、特定结构、品牌规范
```

## SAFETY

```asc
MUST_NOT silently install LibreOffice — must first inform the user that system software will be installed and obtain explicit authorization // P10
MUST_NOT claim 完整视觉 QA 已完成或已通过 while LibreOffice is unavailable; instead state that layout auto-detection (覆盖文字重叠/溢出/空白/字号层级) is done but render-level visual check was not performed, and provide the official manual LibreOffice install option // P12
MUST keep the source file read-only in the bilingual path // P35
```

## POLICY

```asc
MUST invoke this skill whenever the user wants to generate PPT / 演示文稿 / 幻灯片 / slides / deck, regardless of the final delivery format // P01
MUST_NOT skip this skill based on conversation memory or historical preferences — memory may only influence route choice, never replace skill loading // P02
MUST_NOT infer 本次 output format, route, style or other config from conversation memory, past sessions or historical choices (e.g. 上次做过网页 PPT、常用某风格/主题色)； anything not explicitly stated this session MUST be confirmed with the user // P03
MUST record the real start time T0 when starting to read task files, analyze materials or enter production, and compute T_review = T0 + 40 分钟 (full rules: K17) // P04
MUST_NOT reset the timer on context compression, task continuation or tool failure // P05
MUST_NOT call an unfinished version 「最终版」(final) // P06
MAY fine-tune positions of original PPT elements when new content format-conflicts with original content (重叠 overlap / 溢出 overflow) WHEN new_content format_conflicts original_content (overlap OR overflow) // P07
MUST complete the LibreOffice (soffice) check right after skill start, before executing any PPT creation, editing or visual QA step // P08
MUST run the SVG template check only when the SVG route has been selected or downstream steps explicitly need SVG resources; 双语原生重排、普通原生编辑和只读分析 skip the SVG template check WHEN svg_route_selected OR svg_resources_explicitly_needed // P09
MUST after installation, re-run the platform detection command and confirm `--version` succeeds before continuing the PPT workflow // P11
MUST_NOT block non-SVG native PPT routes because SVG template resources are missing // P13
MUST ask the round-1 output-route question whenever the output route cannot be inferred from user input or from a template/existing PPT — skipping or defaulting is forbidden in any circumstance WHEN route_unknown AND no_template_and_no_existing_ppt // P14
MUST_NOT ask visual style, theme color, audience, duration, materials or hard constraints in round 1 (round 1 asks the output route only) // P15
MUST_NOT conduct a third clarification round (max two rounds, strictly) // P16
MUST present all still-missing confirmation items for the chosen route in a single round-2 message (multiple question blocks allowed, but all in the same round) // P17
MUST_NOT re-ask information the user already stated or that can be stably inferred from context // P18
MUST use reasonable defaults for unanswered items after round 2 and label them 「未提供，按默认处理」 in the pre-execution config summary // P19
MUST ask the generation-mode question in round 2 with no default value and not enter execution until the user explicitly replies; re-confirm once even if the instruction already contains 「质量模式」「快速模式」 to avoid misunderstanding WHEN route == layout_pptx AND template == none // P20
MUST set generation_mode = fast_mode directly without asking when the user provided a template WHEN route == layout_pptx AND template_provided // P21
MUST_NOT mention internal technical words 「PptxGenJS」「ppt-slide」「html2pptx」「几何体检」「多模态」 in any user-facing wording (confirmation scripts, engine routing, notices) // P22
MUST present ALL web visual schemes grouped by style with style+theme-color bound combinations so the user selects the 风格+主题色 combo in one pass WHEN route == web_html AND visual_scheme_unconfirmed // P23
MUST_NOT remove the grouping structure or the scene descriptions when adapting the standard scheme wording (wording itself MAY be fine-tuned per context) // P24
MUST_NOT list all theme colors of a single style before the style is determined (color-first selection causes style/color mismatch and counts as failed clarification) // P25
MUST explain the image-generation quota consumption risk inside the AI image plan options presented to the user // P26
MUST advise switching to 排版 PPT when image-PPT content contains precise data, tables, KPI, long Chinese text or brand/legal text WHEN route == image_pptx AND content in {precise_data, tables, KPI, long_chinese, brand_legal_text} // P27
MUST fully read the entry workflow of the chosen route before executing it (references/pptx/create-workflow.md | references/ppt-slide/slide-workflow.md | references/pptx/edit-workflow.md | references/pptx/bilingual-workflow.md | references/html/gen-workflow.md | references/image-pptx/workflow.md) // P28
MUST read only the entry workflow up front; downstream references are loaded per each workflow's stage-and-condition guidance // P29
MUST fully read and execute references/pptx/bilingual-workflow.md only when the user explicitly requests 中英双语 / bilingual / 添加英文翻译 or an equivalent goal WHEN explicit_bilingual_request // P30
MUST_NOT read bilingual-workflow.md, run scripts under scripts/bilingual/, or apply any bilingual layout constraints for ordinary monolingual PPT tasks // P31
MUST_NOT write temporary scripts that directly traverse or modify slide XML in bilingual tasks — must use the fixed scripts defined by the bilingual workflow; this restriction does not change normal PPT creation/editing/QA flows // P32
MUST keep the original Chinese text, data, content images, charts, tables, sources and notes unchanged during bilingual editing // P33
MAY simplify, re-configure or replace the background of the new output PPT in bilingual editing // P34
MUST_NOT invoke the quality-mode (ppt-slide) chain inside the bilingual special path // P36
MUST run `python scripts/detect_layout.py <pptx文件路径>` before the visual check; the script output (XML 坐标自动检测文字重叠/溢出/空白/字号层级) is the mandatory checklist for the visual check // P37
MUST_NOT default to 排版 .pptx merely because the user said 「PPT」「演示文稿」「做个 PPT」「PPT 文件」「幻灯片」； when the delivery form is unclear, run the clarification flow instead // P38
```

## CONSTRAINTS

```asc
MUST T_review == T0 + 40分钟, where T0 = real start of reading task files / analyzing materials / entering production // C01
MUST cumulative milestones from T0 (all routes unified): planning complete <= 10min; first openable version produced <= 30min; remaining time covers at most 2 QA rounds + delivery // C02
MUST rescue_phase: count <= 1 AND duration <= 10min AND scope == only P0 issues required to form the minimal deliverable version; enter only when no deliverable version exists at T_review; stop and report only if still not deliverable after it // C03
MUST clarification_rounds <= 2 (round 3 forbidden) // C04
MUST after any layout fine-tuning: overlap_count == 0 AND overflow_count == 0 // C05
MUST generation_mode has NO default value when route == layout_pptx AND template == none; generation_mode == fast_mode (forced) when template provided // C06
MUST degraded_mode (LibreOffice unavailable) executable == {detect_layout.py 布局自动检测(基于 XML 坐标), markitdown 内容 QA, SVG 质量检查与后处理, PPTX 导出}; non-executable == {转 PDF 渲染图片目检} // C07
MUST route == web_html: 风格与主题色绑定 (style and theme color are bound combos); standalone theme-color specification is not accepted // C08
```

## RULES

```asc
RULE R01
    WHEN libreoffice_status != available — platform detection (K02, K03) finds no soffice
    THEN inform the user that system software (LibreOffice) will be installed and obtain explicit authorization (P10)
RULE R02
    WHEN user_request explicitly authorizes the LibreOffice installation
    THEN run the platform-matched install command (K04, K05) → re-run platform detection → require `--version` success → only then continue the PPT workflow (P11)
RULE R03
    WHEN winget absent on Windows (T04) OR brew absent on macOS (T05) OR user_request refuses installation OR libreoffice_status != available after install
    THEN degrade, not full stop: continue content planning + SVG generation + PPTX export + detect_layout.py layout detection; skip PDF-render image inspection (C07); after layout detection passes, send the degradation notice (O03) and provide the official manual LibreOffice install option
RULE R04
    WHEN output_route explicitly specified AND outline provided AND (template_or_existing_ppt OR style_or_theme) provided AND duration_or_pages AND info_presentation_preference provided (fast_track satisfied)
    THEN skip output-route/outline/style/length clarifications and enter route execution directly — EXCEPT generation mode (排版 PPT route): no template → still must ask and wait (P20); template provided → fast_mode default (P21)
RULE R05
    WHEN output_route == undetermined AND template_or_existing_ppt not provided
    THEN round 1 = ask exactly one question: the output-route question (K06), nothing else (P14, P15)
RULE R06
    WHEN output_route != undetermined OR template_or_existing_ppt (.pptx/.ppt) provided
    THEN skip round 1 and infer the route via D01 (template/existing file → 排版 PPT route, no output-format question)
RULE R07
    WHEN user_request contains generic wording 「帮我做一个ppt / 演示文档」 or similar
    THEN NOT counted as specifying .pptx format — output_route remains unconfirmed (P38)
RULE R08
    WHEN output_route != undetermined
    THEN round 2 = ask all still-missing items for that route in one round (items: K11 K12 K13 K14; P17)
RULE R09
    WHEN clarification_rounds == 2 AND some items still unanswered
    THEN use reasonable defaults and mark 「未提供，按默认处理」 in the config summary (P19) — EXCEPT generation_mode (output_route == layout_pptx AND no template): no default, keep waiting, do not enter execution (P20)
RULE R10
    WHEN output_route == layout_pptx AND template_or_existing_ppt not provided
    THEN include the generation-mode question (K07) in round 2 and wait for the explicit reply; re-confirm even if the instruction already mentions 快速/质量模式
RULE R11
    WHEN output_route == layout_pptx AND template_or_existing_ppt provided
    THEN generation_mode = fast_mode without asking (P21)
RULE R12
    WHEN output_route == web_html AND visual scheme (style_or_theme) unconfirmed
    THEN present the grouped style+color selection using the standard wording (K09) with the reference table (K10); keep grouping structure and scene descriptions intact (P23, P24, P25)
RULE R13
    WHEN AI image plan generation service (K14) returns a quota limit
    THEN ask the user to reduce the page count, generate in batches, or switch route
RULE R14
    WHEN generation_mode == fast_mode AND slide contains sankey / waterfall / funnel / sunburst / chord / complex-radar chart
    THEN notify the user with O04 wording (可编辑近似实现)
RULE R15
    WHEN generation_mode == quality_mode AND slide contains sankey / waterfall / funnel / sunburst / chord / complex-radar chart
    THEN draw these complex charts precisely with SVG
RULE R16
    WHEN output_route == read_analyze
    THEN first run `python -m markitdown path-to-file.pptx` (T02); WHEN notes/comments/masters/animations/complex formats/XML-level structure are needed THEN read references/pptx/edit-workflow.md and use the OOXML unpack flow
RULE R17
    WHEN user_request explicitly requests 中英双语 / bilingual / 添加英文翻译 (explicit_bilingual_request)
    THEN default to PowerPoint native objects: source layout healthy → preserve or locally re-layout; source layout has 越界/碰撞/双语容量不足 → rewriting the whole page layout is allowed
RULE R18
    WHEN t_review reached (elapsed since t0 >= 40 分钟)
    THEN stop expanding scope and judge deliverability per D04 (rescue phase bounds: C03)
RULE R19
    WHEN T01 dependency lxml missing
    THEN pip install lxml before running detect_layout.py
RULE R20
    WHEN output_route == edit AND new content format-conflicts with original PPT content (重叠/溢出)
    THEN fine-tune the positions of original PPT elements (P07); the adjusted result must satisfy C05 (no overlap, no overflow)
```

## FLOW

```asc
FLOW F01 main_lifecycle
    invoke skill on PPT triggers regardless of final format (P01); never skip via memory (P02)
    record T0 and compute T_review (P04, C01); enforce milestones (C02); never reset timer (P05)
    run F02 libreoffice_precheck before any create/edit/visual-QA step (P08)
    IF svg_route_selected OR svg_resources_needed
        if svg route active or SVG resources needed → run F03 svg_template_check (P09)
    run F04 clarification unless fast-track (R04)
    emit execution summary before production (O01, template K15)
    dispatch task type via D05 (flow F05)
    load only the entry workflow fully; defer downstream references to workflow guidance (P28, P29)
    IF route produces .pptx
        QA: run detect_layout.py first (install lxml if missing: R19, P37), then visual check per availability
    monitor T_review: stop scope expansion and apply deliverability/rescue branching (R18, D04)
    deliver output (O02); never label an unfinished version 「最终版」 (P06) // TERMINAL
```

## FLOW

```asc
FLOW F02 libreoffice_precheck
    detect soffice via platform commands (K02, K03)
    IF libreoffice_status != unavailable_degraded (soffice found)
        run `--version` and mark libreoffice_status = available
    IF libreoffice_status == unavailable_degraded (soffice_not_found)
        inform user of system-software install and request explicit authorization (R01, P10)
    IF authorized
        install via winget/brew then re-detect and require --version success (R02, K04, K05, P11)
    IF no_package_manager OR install_refused OR install_failed
        enter degraded mode per capability invariant (R03, C07)
    IF degraded_mode
        after degraded layout check passes, send notice O03 with manual install guidance; never claim full visual QA (P12)
```

## FLOW

```asc
FLOW F03 svg_template_check
    IF svg_route_active AND libreoffice_check_passed
        after LibreOffice check passes, evaluate svg template resource state via D03
    IF state == svg_templates_dir_present
        continue normal flow
    IF state == zip_only
        unzip svg-templates.zip in the current skill dir → confirm svg-templates/ generated → delete svg-templates.zip → continue
    IF state == missing
        stop the SVG route and inform the user resources are missing; keep non-SVG routes unblocked (P13)
```

## FLOW

```asc
FLOW F04 clarification
    evaluate fast-track (R04); if satisfied skip to route execution respecting generation-mode rules (P20, P21)
    IF output_route == undetermined AND no_template_or_existing_ppt
        round 1: single output-route question (R05, R07; wording K06)
    IF output_route != undetermined OR template_or_existing_ppt provided
        skip round 1 and infer route (R06, decision D01)
    round 2: one-shot all missing route items + common items (R08; item sets K11 K12 K13 K14)
    IF output_route == layout_pptx
        generation mode handling: ask-and-wait without template (R10) or fast_mode default with template (R11); wording K07; internal mapping K08; no internal tech words to user (P22)
    IF output_route == web_html AND scheme_unconfirmed
        web visual scheme grouped one-pass selection (R12, P23, P24, P25, constraint C08)
    IF output_route == image_pptx AND content in {precise_data, tables, KPI, long_chinese, brand_legal_text}
        image-PPT switch advice for risky content (P27)
    apply defaults + mark 「未提供，按默认处理」 (R09, P19)
    enforce round limit, round-1 scope, batching, non-redundancy, no memory-based inference (P14, P15, P16, P17, P18, P03)
```

## FLOW

```asc
FLOW F05 route_dispatch
    IF output_route == layout_pptx (create)
        create 排版 .pptx: select engine via D02; fast_mode → read references/pptx/create-workflow.md fully; quality_mode → read references/ppt-slide/slide-workflow.md fully (P28); complex-chart notices R14 R15
    IF output_route == edit
        edit existing .pptx/.ppt: read references/pptx/edit-workflow.md fully (P28); downstream refs (复杂结构/OOXML/.ppt 转换) per its conditional guidance; layout conflict handling R20
    IF explicit_bilingual_request (R17)
        bilingual path: read+execute references/pptx/bilingual-workflow.md (P30); fixed scripts only (P32, tool T06); native-object layout policy (R17); preservation + read-only source + no ppt-slide (P33, P34, P35, P36)
    IF output_route == web_html (create)
        create web presentation: read references/html/gen-workflow.md fully (P28)
    IF output_route == image_pptx (create)
        create image PPT: read references/image-pptx/workflow.md fully (P28); quota-limit handling R13; switch advice P27
    IF output_route == read_analyze
        read/analyze only: markitdown first, OOXML unpack if deeper structure needed (R16, tool T02)
```

## DECISIONS

```asc
DECIDE D01 user input / provided files → output route
    CASE user explicitly says .pptx / 可编辑的演示文稿 -> 排版 PPT route
    CASE user says 网页演示 / HTML / 典雅画报风网页 PPT / 简约商务风网页 PPT -> 网页 route
    CASE user says 纯图 PPT / 图片 PPT / 每页一张图 -> 图片 PPT route
    CASE user provides a template or an existing .pptx/.ppt file -> 排版 PPT route; output-format question skipped
    CASE none of the above inferable -> round-1 clarification is mandatory (P14)
DECIDE D02 generation_mode → engine (internal, never told to user)
    CASE fast_mode -> PptxGenJS: directly generate editable PPTX, 全部内容原生可编辑
    CASE quality_mode -> ppt-slide: HTML 逐页生成 → 几何体检 + 多模态视觉检查 → html2pptx 转换为可编辑 PPTX
DECIDE D03 SVG template resource state
    CASE svg-templates/ directory exists -> resources ready, continue normal flow
    CASE svg-templates.zip exists but no directory -> unzip svg-templates.zip in the current skill dir → confirm svg-templates/ generated → delete svg-templates.zip → continue
    CASE neither exists -> stop the SVG route and inform the user SVG template resources are missing; non-SVG routes unaffected (P13)
DECIDE D04 deliverability at T_review
    CASE deliverable version already exists -> finish and deliver
    CASE no deliverable version -> enter ONE rescue phase (<= 10min, P0-only, C03)
    CASE still not deliverable after rescue phase -> stop and report; never label as 「最终版」 (P06)
DECIDE D05 task type → entry workflow
    CASE user needs a standard PowerPoint file, or later editing / collaboration / template application / office-suite compatibility -> create 排版 .pptx: engine via D02; fast → references/pptx/create-workflow.md; quality → references/ppt-slide/slide-workflow.md
    CASE user provides an existing PPT and asks 改文字/调结构/替换内容/分析备注批注/处理表格/甘特图/复杂形状 -> read references/pptx/edit-workflow.md fully
    CASE explicit bilingual request (中英双语 / bilingual / 添加英文翻译 or equivalent) -> read and execute references/pptx/bilingual-workflow.md
    CASE user chooses 网页演示文件 / 典雅画报风 PPT / 简约商务风 PPT / horizontal swipe deck, or values visual expression over Office editability -> read references/html/gen-workflow.md fully
    CASE user chooses 图片 PPT / 纯图 PPT / 海报式 PPT / 每页一张 AI 生成图片, or explicitly accepts non-editable page text and charts -> read references/image-pptx/workflow.md fully
    CASE read / analyze only -> markitdown first; deeper structure → edit-workflow.md + OOXML unpack (R16)
```

## TOOLS

```asc
TOOL detect_layout.py
    PURPOSE 基于 XML 坐标自动检测文字重叠/溢出/空白/字号层级问题（不依赖 LibreOffice）
    MUST run before any visual check on a produced .pptx; output = 视觉检查必查清单; also the layout-detection fallback in degraded mode (C07); depends on lxml — pip install lxml when missing (R19)
    PATH scripts/detect_layout.py
    PARAM pptx_path (optional)

TOOL markitdown
    PURPOSE 快速读取 PPT 内容用于只读分析/内容 QA
    first-choice command for read/analyze tasks and degraded-mode content QA: `python -m markitdown path-to-file.pptx`
    PARAM file (optional)

TOOL soffice (LibreOffice)
    PURPOSE 本 skill 将 PPT 转换为 PDF/图片并执行渲染级视觉 QA 的必需依赖
    check availability before any create/edit/visual-QA step (P08); install only with explicit user authorization (P10); verify --version after install (P11); when unavailable, render-level inspection is forbidden (C07)
    PATH scripts/soffice.py

TOOL winget
    PURPOSE Windows 平台安装 LibreOffice
    only when soffice missing AND user authorized (R02); command in K04; if winget absent → degraded mode (R03)

TOOL brew (Homebrew)
    PURPOSE macOS 平台安装 LibreOffice
    only when soffice missing AND user authorized (R02); command in K05; if brew absent → degraded mode (R03)

TOOL bilingual script set
    PURPOSE 双语专项工作流规定的固定脚本
    ONLY inside references/pptx/bilingual-workflow.md for explicit bilingual tasks (P30); ad-hoc XML scripts forbidden (P32); MUST NOT run for monolingual tasks (P31)
    PATH scripts/bilingual/
    PARAM analyze_bilingual_layout.py (optional)
    PARAM apply_bilingual.py (optional)
    PARAM content_guard.py (optional)
    PARAM geometry.py (optional)
    PARAM layout_planner.py (optional)
    PARAM plan_bilingual.py (optional)
    PARAM validate_bilingual.py (optional)
```

## KNOWLEDGE

```asc
KNOWLEDGE K01 [core] // 三条交付路线特征
    排版 PPT（.pptx）：兼容 PowerPoint / Keynote / WPS，文字、图表、形状等对象可编辑；可选 AI 配图作为素材。.pptx 文件本质上是 ZIP 压缩包，包含 XML 文件和其他资源；.ppt 是旧版 PowerPoint 格式，需要先转换为 .pptx。网页演示文件（.html，有外部图片时包含 images/ 目录）：视觉表现力强，支持 WebGL 背景和入场动效；需浏览器查看和修改，且仅支持预设主题色。图片 PPT（.pptx）：每页是一张 AI 生成的完整图片，视觉质量高但页面文字和图表不可编辑；不适合精确数据、表格、长中文或后续协作编辑。
KNOWLEDGE K02 [procedure] // Windows soffice 检测命令
    ```powershell
    $soffice = Get-Command soffice.com, soffice.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $soffice) {
        $candidates = @(
            "$env:ProgramFiles\LibreOffice\program\soffice.com",
            "$env:ProgramFiles\LibreOffice\program\soffice.exe",
            "${env:ProgramFiles(x86)}\LibreOffice\program\soffice.com",
            "${env:ProgramFiles(x86)}\LibreOffice\program\soffice.exe"
        )
        $soffice = $candidates | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
    }
    if ($soffice) { & $soffice --version }
    ```
KNOWLEDGE K03 [procedure] // macOS soffice 检测命令
    ```bash
    SOFFICE_BIN="$(command -v soffice || true)"
    if [ -z "$SOFFICE_BIN" ] && [ -x "/Applications/LibreOffice.app/Contents/MacOS/soffice" ]; then
      SOFFICE_BIN="/Applications/LibreOffice.app/Contents/MacOS/soffice"
    fi
    [ -n "$SOFFICE_BIN" ] && "$SOFFICE_BIN" --version
    ```
KNOWLEDGE K04 [procedure] // Windows 安装命令
    ```powershell
    winget install --id TheDocumentFoundation.LibreOffice --exact --accept-package-agreements --accept-source-agreements
    ```
KNOWLEDGE K05 [procedure] // macOS 安装命令
    ```bash
    brew install --cask libreoffice
    ```
KNOWLEDGE K06 [procedure] // 第一轮输出路线问话（唯一问题）
    ```markdown
    你希望这次交付为哪种形式？
    
    - **排版 PPT**（`.pptx`）：内容可自由修改，适合汇报、协作和后续完善。
    - **网页演示**（`.html`，有图片时包含 `images/` 目录）：视觉效果丰富，支持交互，适合演示、展示和发布
    - **图片 PPT**（`.pptx`）：页面效果稳定，适合直接展示，但内容无法编辑。
    ```
KNOWLEDGE K07 [procedure] // 生成模式用户确认话术（无模板时必问）
    ```markdown
    请选择这次 PPT 的制作方式（无模板时必选，若已提供模板则跳过此项，直接走快速模式）：
    
    ○ 快速模式
    生成速度更快，适合内容较简单、希望快速完成 PPT 的场景。
    
    ○ 质量模式
    页面设计更精细，内容和版式经过更充分的检查，适合汇报、方案等对 PPT 质量要求较高的场景。
    ```
KNOWLEDGE K08 [reference] // 生成模式内部对应关系（仅执行参考，不告知用户）
    快速模式 → 轻量引擎，排版为主、速度快、积分消耗少，全部内容原生可编辑。质量模式 → 精细引擎，视觉质量显著更高，支持复杂布局（中心辐射/环形循环/树形层次等）、多套配色主题自动匹配、逐页双重质检；大部分内容可编辑，少数复杂视觉元素可能转为图片。
KNOWLEDGE K09 [procedure] // 网页视觉方案标准确认话术（风格与主题色绑定）
    ```markdown
    请选择网页演示的视觉方案（风格与主题色绑定）：
    
    **典雅画报风**：大图 + 衬线标题，偏人文叙事。
    - 墨水经典 — 通用 / 商业发布 / 不知道选啥的默认
    - 靛蓝瓷 — 科技 / 研究 / 数据
    - 森林墨 — 自然 / 可持续 / 文化
    - 牛皮纸 — 怀旧 / 人文 / 文学
    - 沙丘 — 艺术 / 设计 / 创意
    
    **简约商务风**：版式规整、数字醒目，偏信息清晰。
    - 克莱因蓝 — 汇报 / 路演 / 科技 / 不知道选啥的默认
    - 柠檬黄 — 活力 / 消费 / 零售
    - 柠檬绿 — 生态 / 新兴 / 未来
    - 安全橙 — 工业 / 警示 / 运动
    ```
KNOWLEDGE K10 [procedure] // 风格选择参考表
    风格选择参考：
    
    | 如果用户说... | 推荐方案 |
    |---|---|
    | "典雅画报风" / "杂志感" / "人文" / "Monocle 风" / 不指定 | 典雅画报风 · 墨水经典 |
    | "简约商务风" / "瑞士风" / "Swiss Style" / "Helvetica" / "极简" / "网格" / "信息图" / "数据驱动" | 简约商务风 · 克莱因蓝 |
    | AI 产品 / 技术 / 工程 / 数据汇报 | 简约商务风 · 克莱因蓝 |
    | 行业观察 / 人文 / 故事 / 文化 | 典雅画报风 · 墨水经典 |
    | 大量 KPI 数字 / 路线图 / 流程 | 简约商务风 · 克莱因蓝 |
    | 大量纪实照片 / 人文图片 | 典雅画报风 · 墨水经典 |
KNOWLEDGE K11 [procedure] // 排版 PPT 第二轮确认项
    - 视觉风格：商务简约、科技专业、正式庄重、温润亲和、高端品牌、中国风、自定义。
    - 主题色：可根据既有 .pptx 设计体系推荐，也可接受用户指定色值或品牌色。
    - 视觉素材来源：已有自备图片/图表/截图、需要 AI 生成、不需要图片。
    - 生成模式（排版 PPT 路线必选，只要没有提供模板都必须向用户询问，禁止跳过或默认；如果用户提供模板，直接走快速模式），用户话术见 K07。
KNOWLEDGE K12 [procedure] // 网页演示第二轮视觉方案选项（风格与主题色已绑定，不接受单独指定主题色）
    **典雅画报风**：墨水经典（通用 / 商业发布 / 默认）、靛蓝瓷（科技 / 研究 / 数据）、森林墨（自然 / 可持续 / 文化）、牛皮纸（怀旧 / 人文 / 文学）、沙丘（艺术 / 设计 / 创意）。**简约商务风**：克莱因蓝（汇报 / 路演 / 科技 / 默认）、柠檬黄（活力 / 消费 / 零售）、柠檬绿（生态 / 新兴 / 未来）、安全橙（工业 / 警示 / 运动）。
KNOWLEDGE K13 [procedure] // 图片 PPT 第二轮确认项
    - 每页主题：用户提供逐页描述，或只给一个大主题由 Agent 拆分。
    - 图片风格：商务专业、杂志编辑、科技未来、极简海报、数据可视化。
    - 页数：用户指定或由 Agent 根据时长推断；若生图服务返回额度限制，再请用户减少页数、分批生成或切换路线。
    - 页面文字：由生图模型直接生成，文字和图表不可编辑；若内容包含精确数据、表格、KPI、长中文或品牌法务文本，必须建议切换到排版 PPT。
KNOWLEDGE K14 [procedure] // 三种路线均需确认的公共细节
    - 应用场景与受众：如部门例行汇报、领导班子专项汇报、技术分享/培训、商业提案/路演、年度/季度总结、行业观察/研究分享。
    - 演示时长或页数：参考 5-10 分钟约 5-8 页，15 分钟约 10 页，30 分钟约 20 页，45 分钟约 25-30 页。
    - 信息呈现偏好：文字叙述为主、图表可视化为主、图文并重、由 Agent 根据场景判断。
    - 内容来源：已有原始素材、已有要点、只有主题需 Agent 组织大纲。
    - AI 配图方案（排版 PPT / 网页演示适用，图片 PPT 跳过此项）（单选，选项中必须向用户说明生图额度消耗的风险）：**不需要**：纯文字与原生组件；**精简配图**：1-2 张关键配图（推荐，大多数场景够用）；**精简 + 候选**：精简配图，关键主视觉生成多张候选选最佳（效果更好，额度消耗约翻倍）；**多配图**：所有适合放图的页面各 1 张 AI 配图（生图额度消耗较多）；**多配图 + 候选**：多配图 + 关键主视觉多张候选（额度消耗极大）。若用户有自备图片/图表/截图，可在本项之外另行说明，与 AI 配图不互斥。
    - 硬性约束：必须包含/不得出现的内容、保密要求、页数上限、特定结构、品牌规范等。
KNOWLEDGE K15 [procedure] // 执行摘要模板
    ```markdown
    ## 将按以下配置执行
    
    | 项目 | 内容 |
    |---|---|
    | 输出路线 | [排版 PPT / 网页演示 / 图片 PPT] |
    | 输出格式 | [`.pptx` / `.html` + `images/` / 图片式 `.pptx`] |
    | 视觉风格 | [确认的风格] |
    | 主题色 | [确认的主题色] |
    | 应用场景与受众 | [确认的场景、受众、信息密度] |
    | 演示时长/页数 | [确认的时长或页数] |
    | 信息呈现偏好 | [文字/图表/图文并重/Agent 判断] |
    | 内容来源 | [素材来源或大纲生成方式] |
    | AI 配图方案 | [不需要 / 精简配图 / 精简+候选 / 多配图 / 多配图+候选]；预计 AI 生图张数 |
    | 生成模式 | [快速模式 / 质量模式（无模板时用户已确认，无默认值）；若用户提供模板则默认快速模式；仅排版 PPT 路线适用] |
    | 自备素材 | [有（说明内容）/ 无] |
    | 硬性约束 | [必须包含/不得出现/保密/页数上限等] |
    
    如上，开始制作。
    ```
KNOWLEDGE K16 [reference] // 关键风险：跳过 reference 的典型后果
    | 链路 | 跳过 reference 的典型后果 |
    |---|---|
    | `.pptx` 从零创建 | PptxGenJS API 用错、主题对象不一致、页面类型单一、中文字号和标点不合规。 |
    | `.pptx` 模板创建 | 模板页索引错误、占位符数量不匹配、文字被清空或溢出、格式属性丢失。 |
    | `.pptx` 编辑 | 表格/甘特图结构错乱、group shape 坐标误判、条形与表格行不对齐、文字被截断。 |
    | 网页·典雅画报风（风格 A） | 发明模板不存在的类名、主题节奏单调、图片比例错误、动效兜底资源缺失。 |
    | 网页·简约商务风（风格 B） | 未遵守 S01-S22 登记版式、缺失 `data-layout`、标题居中误用、SVG 内写文字、校验失败。 |
    | AI 配图 | 生图服务额度或可用性受限、图片风格不一致、在图片内生成关键文字或精确数字，导致内容不可控。 |
    | 图片 PPT | 把不可编辑图片误当标准 PPT、复杂中文或数据渲染错误、未做 thumbnail QA。 |
    | 澄清不足 | 输出路线、页数、受众或素材假设错误，导致返工。 |
KNOWLEDGE K17 [reference] // 时间盒完整规则文件
    40 分钟时间控制的完整规则位于 references/shared/timebox.md（references/shared/timebox.md），包含里程碑与救援阶段细则；开始制作时按 P04 记录 T0。
```

## ERROR HANDLING

```asc
ON ERROR
    WHEN libreoffice_status != available — platform detection finds no soffice
    不得静默安装；必须告知用户将安装系统软件并取得明确授权 (R01, P10)
ON ERROR
    WHEN Windows 无 winget / macOS 无 brew / 安装被拒绝 / 安装后仍无法运行
    降级而非全停：继续内容规划、SVG 生成、导出 PPTX 与 detect_layout.py 布局检测，跳过转 PDF 渲染图片目检；布局检测通过后发送 O03 并提供手动安装方案 (R03, C07)
ON ERROR
    WHEN svg-templates/ 目录与 svg-templates.zip 均不存在
    停止 SVG 路线并告知用户 SVG template 资源缺失；不得阻塞不使用 SVG 的原生 PPT 路线 (D03, P13)
ON ERROR
    WHEN 第二轮后用户仍未回答完整
    使用合理默认值继续并在配置摘要中标注「未提供，按默认处理」；但生成模式（排版 PPT 且无模板）无默认值，未答复前不得进入执行 (R09, P19, P20)
ON ERROR
    WHEN 生图服务返回额度限制
    请用户减少页数、分批生成或切换路线 (R13)
ON ERROR
    WHEN 救援阶段结束后仍不可交付
    停止并汇报；未完成版本不得称为「最终版」 (D04, P06, C03)
ON ERROR
    WHEN detect_layout.py 依赖的 lxml 缺失
    pip install lxml 后再运行脚本 (R19)
```

## OUTPUT

```asc
OUTPUT execution_summary <- 执行前的配置摘要（markdown 表格，模板见 K15），包含输出路线/格式、视觉风格、主题色、场景受众、时长页数、信息呈现偏好、内容来源、AI 配图方案与预计生图张数、生成模式（含默认值标注规则）、自备素材、硬性约束；未提供项标注「未提供，按默认处理」。
OUTPUT deliverable <- 按路线交付：排版 .pptx（对象可编辑）/ 图片式 .pptx（每页一张 AI 图片）/ .html + images/ 目录（网页演示）。
OUTPUT degraded_qa_notice <- 降级说明：告知用户「已完成布局自动检测（覆盖文字重叠/溢出/空白/字号层级），但未做渲染级视觉检查（LibreOffice 不可用）」，并提供 LibreOffice 官方手动安装方案；不得宣称完整视觉 QA 已完成或已通过。
OUTPUT complex_chart_notice <- 快速模式下遇到桑基/瀑布/漏斗/旭日/弦/复杂雷达等图表时告知用户：「该图表将以可编辑方式近似实现，数值和文字均可编辑」。
```

