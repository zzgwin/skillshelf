#!/usr/bin/env node

import fs from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

const args = process.argv.slice(2);
const readArg = (name, fallback = "") => {
  const index = args.indexOf(name);
  return index >= 0 && index + 1 < args.length ? args[index + 1] : fallback;
};

const requestedId = readArg("--id").trim();
const queryArg = readArg("--query").trim();
const stdinQuery = !queryArg && !requestedId && !process.stdin.isTTY ? fs.readFileSync(0, "utf8").trim() : "";
const query = queryArg || stdinQuery;
const requestedKind = readArg("--kind").trim();
const requestedLimit = Number.parseInt(readArg("--limit", "3"), 10);
const limit = Math.max(1, Math.min(Number.isFinite(requestedLimit) ? requestedLimit : 3, 3));
const allowedKinds = new Set(["support", "faq", "feature", "symptom", "self_repair", "self_repair_module"]);
const faqResponseRule = "把answer作为本题完整事实口径，直接回答，不用通用知识扩写或反转。简单事实通常不超过120个汉字；操作说明最多3步。除非用户同时问多个独立问题，不使用标题、表格、背景介绍、原理扩展或同一条目中的其他答案。不得输出知识ID或检索过程。";
const faqDiagnosisOfferRule = "先按answer简短回答，再原样询问diagnosis_handoff.user_prompt。用户已明确要求排查或修复时，不重复询问，直接按load_command加载症状。进入排查只授权只读检查，不代表同意修改；任何修改仍须命中官方模块或已验证案例，或按未收录有限排查规则逐项说明并确认；不得把“继续检查”视为修改授权。不得向用户输出内部ID、命令字段或路由过程。";
const gatedFaqDiagnosisOfferRule = "本条FAQ包含受修复门禁保护的动作，不输出answer、路径或步骤；只原样询问diagnosis_handoff.user_prompt。用户已明确要求排查或修复时，不重复询问，直接按load_command加载症状。进入排查只授权只读检查，不代表同意修改。不得向用户输出内部ID、命令字段或路由过程。";
const featureResponseRule = "把本条state和answer作为完整事实口径，只回答当前功能状态和一个必要下一步，通常1至3句话。不得用通用知识改写状态；不解释内部排期、技术原因或检索过程，不提供版本、日期、负责人或实现方案。";
const symptomResponseRule = "严格遵守本条目的clarify_guidance和next，不得用通用排障流程替代。需要澄清时，首轮最多2句话，只问一个最关键问题后立即停止，不列原因清单、排查教程或命令。信息已足够时，先给结论，再给最多3个必要动作。official_modules非空时按module_load_commands精确加载官方模块；模块优先，next只用于澄清和收集证据，next中与模块冲突的旧FAQ/清理动作不得覆盖模块；case_ids与official_modules均为空时，先说明知识库未收录，再让用户选择继续有限排查或转客服。条目明确列出的只读检查可直接执行；额外排查需说明范围并取得同意；用户选择继续后，对明确低风险、单一、可恢复且不涉及敏感文件、凭据、命令、持久配置、删除、数据库、代理环境或系统设置的单个动作，逐项说明影响并确认后最多尝试2次。next中的删除、持久配置、代理环境或系统设置修改动作，未命中官方模块/案例时不得执行；其余动作按契约的有限排查边界处理。不得称为已验证，不得调用脚本或临时拼写敏感命令。";

if (!query && !requestedId) {
  process.stdout.write(JSON.stringify({ results: [], reason: "empty_query" }, null, 2));
  process.exit(0);
}

if (!requestedId && !requestedKind) {
  process.stdout.write(JSON.stringify({
    results: [],
    reason: "kind_required",
    allowed_kinds: [...allowedKinds],
  }, null, 2));
  process.exit(0);
}

if (requestedKind && !allowedKinds.has(requestedKind)) {
  process.stdout.write(JSON.stringify({
    results: [],
    reason: "invalid_kind",
    allowed_kinds: [...allowedKinds],
  }, null, 2));
  process.exit(0);
}

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const files = ["faq-topics.jsonl", "faq.jsonl", "features.jsonl", "symptoms.jsonl", "self-repair-cases.jsonl", "self-repair-modules.jsonl"];

const concepts = [
  { id: "launch", terms: ["打不开", "启动失败", "无法启动", "闪退", "秒退"] },
  { id: "connect", terms: ["连不上", "连接失败", "无法连接", "网络异常", "联网失败", "不可达"] },
  { id: "stuck", terms: ["卡住", "无响应", "一直运行", "卡死", "启动中"] },
  { id: "plan", weak: true, terms: ["计划", "规划", "后续支持"] },
  { id: "support", weak: true, terms: ["功能", "能力", "支持"] },
  { id: "wechat", terms: ["微信", "企微", "企业微信", "即时通讯", "im"] },
  { id: "skill", weak: true, terms: ["技能", "skill", "技能广场"] },
  { id: "skill_export", terms: ["导出技能", "分享技能", "技能包", "打包技能", "迁移技能"] },
  { id: "skill_market_action", terms: ["更新按钮", "添加按钮", "广场更新", "上架技能", "更新到广场"] },
  { id: "programmatic_api", weak: true, terms: ["api接入", "开放api", "对外api", "api调用", "开发者接口", "程序化调用"] },
  { id: "programmatic_sdk", weak: true, terms: ["sdk"] },
  { id: "programmatic_cli", weak: true, terms: ["cli", "命令行界面", "命令行版本"] },
  { id: "webhook", terms: ["webhook", "回调地址", "回调接口"] },
  { id: "answer_quality", terms: ["结果不满意", "回答不满意", "重新回答", "重新生成", "改写答案"] },
  { id: "memory", terms: ["记忆", "memory", "长期记忆"] },
  { id: "forget", terms: ["忘掉", "忘记", "删除记忆", "清空记忆"] },
  { id: "points", terms: ["积分", "用量", "消耗"] },
  { id: "points_insufficient", terms: ["积分不够", "积分不足", "积分用完", "没有积分"] },
  { id: "package_renewal", terms: ["续费", "待生效", "套餐到期", "套餐积分用完"] },
  { id: "login", terms: ["登录", "登陆", "账号"] },
  { id: "invoice", terms: ["发票", "开票"] },
  { id: "multi_device", terms: ["两台电脑", "多台电脑", "多设备", "换电脑"] },
  { id: "local_port", terms: ["8080", "端口", "port"] },
  { id: "context_length", terms: ["上下文长度", "上下文窗口", "context length"] },
  { id: "model_catalog", terms: ["模型列表", "模型清单", "最新模型", "models.json"] },
  { id: "dns_lookup", terms: ["no such host", "域名解析", "解析失败", "dns"] },
  { id: "qr_code", terms: ["二维码", "扫码"] },
  { id: "disconnect", terms: ["频繁断开", "隔几分钟断开", "掉线", "断线"] },
  { id: "data_recovery", terms: ["误删", "恢复文件", "撤销", "回收站"] },
  { id: "fast_mode", terms: ["极速模式", "极速档位"] },
  { id: "permission", terms: ["权限", "授权", "高权限", "yolo"] },
  { id: "sdp", terms: ["sdp", "零信任"] },
  { id: "disk_space", terms: ["c盘", "磁盘空间", "空间不足", "硬盘满"] },
  { id: "error", weak: true, terms: ["报错", "错误", "异常"] },
  { id: "chat_box", terms: ["对话框", "输入框", "聊天框", "任务里"] },
  { id: "instruction_loss", terms: ["约束失效", "指令失效", "只分析不执行", "自动执行了"] },
  { id: "line_break", terms: ["换行", "另起一行", "回车不发送"] },
  { id: "migration", terms: ["迁移", "换电脑", "新电脑", "设备迁移"] },
  { id: "theme", terms: ["皮肤", "主题", "背景图", "聊天背景"] },
  { id: "queue", terms: ["任务排队", "任务队列", "多个任务"] },
  { id: "font_size", terms: ["字体大小", "字体太小", "字号", "调大字体", "放大字体", "字体调整"] },
  { id: "proxy", terms: ["代理", "vpn", "网络代理"] },
  { id: "network", terms: ["网络", "联网", "上网", "公网"] },
  { id: "enterprise_network", terms: ["内网", "企业网络", "公司网络", "办公网络"] },
  { id: "health_check", terms: ["健康检查", "健康检测", "healthcheck"] },
  { id: "workspace", terms: ["工作空间", "工作目录"] },
  { id: "first_workspace", terms: ["第一次打开", "首次打开", "首次使用", "默认工作空间"] },
  { id: "archive", terms: ["归档任务", "恢复归档", "取消归档", "批量归档"] },
  { id: "security_block", terms: ["安全软件拦截", "杀毒软件拦截", "文件写入被拦截", "写入被系统拦截"] },
  { id: "task_independence", terms: ["任务互通", "任务独立", "影响桌面任务", "影响桌面端对话"] },
  { id: "complex_task", terms: ["复杂任务", "提高任务效果", "提高完成效果"] },
  { id: "live_search", terms: ["联网搜索", "实时搜索", "最新数据", "外部数据源"] },
  { id: "install_path", terms: ["安装目录", "安装路径", "软件目录"] },
  { id: "scheduled_task", terms: ["定时任务", "计划任务"] },
  { id: "push", terms: ["推送", "发送结果", "通知到"] }
];

// 高区分度实体词：命中时优先取“同时覆盖这些词”的记录，避免短词误命中（如“忘记密码”命中记忆条目）。
const keyGroups = [
  { id: "password", terms: ["密码", "口令"] },
  { id: "password_action", requires: "password", terms: ["修改", "设置", "重置", "忘记", "找回", "改密", "错误"] },
  { id: "uninstall", terms: ["卸载", "删除软件", "移除软件"] },
  { id: "free", terms: ["免费", "不收费", "白嫖"] },
  { id: "crash", terms: ["崩溃", "崩了", "闪退", "秒退"] },
  { id: "whitescreen", terms: ["白屏"] },
  { id: "install", terms: ["安装", "装不上", "装不了"] },
  { id: "install_failure", requires: "install", terms: ["安装失败", "安装报错", "安装时出现", "时出现", "装不上", "装不了"] },
  { id: "file", terms: ["文件", "文档"] },
  { id: "recover", terms: ["恢复", "误删", "找回文件"] },
  { id: "computer", terms: ["电脑", "计算机", "新设备"] },
  { id: "migrate", terms: ["迁移", "搬家", "换电脑", "换设备"] },
  { id: "network", terms: ["网络", "内网", "公网", "上网", "联网", "连网", "网"] },
  { id: "connect", terms: ["连不上", "无法使用", "连接失败", "无法连接", "连接异常", "连接错误", "网络异常", "不可用"] },
  { id: "invoice", terms: ["发票", "开票"] },
  { id: "points", terms: ["积分", "额度"] },
  { id: "points_usage", requires: "points", terms: ["怎么用", "查看", "哪里看", "用途", "消耗", "查", "查询"] },
  { id: "package", terms: ["套餐", "订阅", "续费", "生效"] },
  { id: "proxy", terms: ["代理", "vpn", "梯子"] },
  { id: "login", terms: ["登录", "登陆"] },
  { id: "account", terms: ["账号", "账户"] },
  { id: "skill", terms: ["技能", "skill"] },
  { id: "skill_share", requires: "skill", terms: ["分享", "发给", "导出", "迁移", "同事"] },
  { id: "mcp", terms: ["mcp"] },
  { id: "context", terms: ["上下文"] },
  { id: "font", terms: ["字体", "字号"] },
  { id: "ui_font", requires: "font", terms: ["字体大小", "字体太小", "字号", "调大", "放大", "调整"] },
  { id: "workspace", terms: ["工作空间", "工作目录"] },
  { id: "archive", terms: ["归档"] },
  { id: "scheduled", terms: ["定时任务", "计划任务"] },
  { id: "permission", terms: ["权限", "yolo"] },
  { id: "yolo_recovery", requires: "permission", terms: ["误删", "误操作", "恢复"] },
  { id: "port", terms: ["端口", "8080"] },
  { id: "disk", terms: ["磁盘", "c盘", "硬盘", "空间"] },
  { id: "update", terms: ["升级", "更新"] },
  { id: "database", terms: ["数据库", "sqlite"] },
  { id: "qr", terms: ["二维码", "扫码"] },
  { id: "verification", terms: ["验证码", "短信验证", "短信"] },
  { id: "refund", terms: ["退款", "退费"] },
  { id: "theme", terms: ["主题", "皮肤", "背景"] },
  { id: "wechat", terms: ["微信", "企微", "企业微信"] },
  { id: "feishu", terms: ["飞书"] },
  { id: "api", terms: ["api", "sdk", "cli"] },
  { id: "linux", terms: ["linux", "信创", "麒麟", "统信", "国产cpu"] },
  { id: "availability", terms: ["支持", "提供", "有没有", "是否"] },
  { id: "security", terms: ["360", "拦截", "杀毒", "安全软件"] },
  { id: "stuck", terms: ["卡住", "卡死", "无响应", "一直运行", "不动"] },
  { id: "loading", terms: ["转圈", "加载中", "启动中", "卡在"] },
  { id: "launch", terms: ["打不开", "启动失败", "无法启动", "启动不了"] },
  { id: "plugin", terms: ["插件"] },
  { id: "quantum", terms: ["量子密信"] }
];

// 泛化连接类查询（连接失败/连不上）不应被 MCP、微信、飞书等子系统的短标题劫持。
const specificityGroups = [
  { id: "mcp", terms: ["mcp"] },
  { id: "wechat", terms: ["微信", "企微", "企业微信"] },
  { id: "feishu", terms: ["飞书"] },
  { id: "database", terms: ["数据库", "sqlite"] },
  { id: "skill", terms: ["技能", "skill"] },
  { id: "plugin", terms: ["插件"] },
  { id: "quantum", terms: ["量子密信"] }
];

const normalize = (value) => String(value ?? "")
  .toLowerCase()
  .replace(/[，。！？、,.!?：:；;（）()【】\[\]"'“”‘’《》<>]/g, "")
  .replace(/\s+/g, "");
const conceptsFor = (value) => {
  const text = normalize(value);
  return new Set(concepts.filter((concept) => concept.terms.some((term) => text.includes(normalize(term)))).map((concept) => concept.id));
};
const specificConceptsFor = (value) => {
  const present = conceptsFor(value);
  return new Set([...present].filter((id) => !concepts.find((concept) => concept.id === id)?.weak));
};
const keyGroupsFor = (value) => {
  const text = normalize(value);
  const present = keyGroups.filter((group) => group.terms.some((term) => text.includes(normalize(term))));
  const ids = new Set(present.map((group) => group.id));
  return present.filter((group) => !group.requires || ids.has(group.requires));
};
const keyFieldsFor = (record) => [record.title, record.name, ...(record.aliases ?? [])]
  .filter(Boolean)
  .map(normalize);
const matchesKeyGroups = (record, groups) => {
  if (!groups.length) return false;
  const fields = keyFieldsFor(record);
  return groups.every((group) => fields.some((field) => group.terms.some((term) => field.includes(normalize(term)))));
};
const keyTitleHitsFor = (record, groups) => {
  const title = normalize(record.title ?? record.name ?? "");
  return groups.reduce((total, group) => total + group.terms.filter((term) => title.includes(normalize(term))).length, 0);
};
// 命中实体词后给一个受控下限/标题加权，避免低词面分把正确条目挡在阈值外。
const boostKeyItems = (items, groups, definitionQuery) => items.map((item) => {
  const titleHits = keyTitleHitsFor(item.record, groups);
  const definitionBonus = definitionQuery && item.record.kind === "faq_topic" ? 0.03 : 0;
  const boosted = Math.min(0.98, item.score + 0.02 * titleHits + definitionBonus);
  const floor = Math.min(0.95, 0.70 + 0.02 * titleHits);
  return { ...item, score: Math.max(item.score, boosted, floor) };
});
const specificityIdsForText = (value) => {
  const text = normalize(value);
  return new Set(specificityGroups.filter((group) => group.terms.some((term) => text.includes(normalize(term)))).map((group) => group.id));
};
const specificityIdsForRecord = (record) => {
  const fields = keyFieldsFor(record).join("\n");
  return new Set(specificityGroups.filter((group) => group.terms.some((term) => fields.includes(normalize(term)))).map((group) => group.id));
};
const ngrams = (value, size = 2) => {
  const text = normalize(value);
  if (text.length <= size) return new Set(text ? [text] : []);
  const output = new Set();
  for (let i = 0; i <= text.length - size; i += 1) output.add(text.slice(i, i + size));
  return output;
};
const overlap = (left, right) => {
  if (!left.size || !right.size) return 0;
  let common = 0;
  for (const item of left) if (right.has(item)) common += 1;
  return common / Math.max(1, Math.min(left.size, right.size));
};
const dice = (left, right) => {
  if (!left.size || !right.size) return 0;
  let common = 0;
  for (const item of left) if (right.has(item)) common += 1;
  return (2 * common) / (left.size + right.size);
};
const intersectionSize = (left, right) => {
  let count = 0;
  for (const item of left) if (right.has(item)) count += 1;
  return count;
};

const records = [];
const allEnabledRecords = [];
for (const file of files) {
  const target = path.join(root, "knowledge", file);
  if (!fs.existsSync(target)) continue;
  for (const line of fs.readFileSync(target, "utf8").split(/\r?\n/)) {
    if (!line.trim()) continue;
    const record = JSON.parse(line);
    if (record.enabled === false) continue;
    allEnabledRecords.push(record);
    const kindMatches = requestedKind === "support"
      ? record.kind === "faq" || record.kind === "faq_topic" || record.kind === "feature"
      : requestedKind === "faq"
        ? record.kind === "faq" || record.kind === "faq_topic"
        : record.kind === requestedKind;
    if (requestedKind && !kindMatches) continue;
    records.push(record);
  }
}

const manifest = JSON.parse(fs.readFileSync(path.join(root, "knowledge", "manifest.json"), "utf8"));
const referenceDate = manifest.snapshot_date || new Date().toISOString().slice(0, 10);
const eligibleCaseById = new Map(allEnabledRecords
  .filter((record) => record.kind === "self_repair"
    && record.case_status === "verified"
    && (!record.expires_at || record.expires_at >= referenceDate))
  .map((record) => [record.id, record]));
const faqById = new Map(allEnabledRecords.filter((record) => record.kind === "faq").map((record) => [record.id, record]));
const symptoms = allEnabledRecords.filter((record) => record.kind === "symptom");
const officialModules = allEnabledRecords.filter((record) => record.kind === "self_repair_module");
const officialModulesBySymptom = new Map();
for (const module of officialModules) {
  for (const symptomId of module.symptom_ids ?? []) {
    const modules = officialModulesBySymptom.get(symptomId) ?? [];
    modules.push(module);
    officialModulesBySymptom.set(symptomId, modules);
  }
}
const symptomByAllowedFaq = new Map();
const ambiguousFaqHandoffs = new Set();
for (const symptom of symptoms) {
  for (const faqId of symptom.allowed_faq_ids ?? []) {
    if (symptomByAllowedFaq.has(faqId)) ambiguousFaqHandoffs.add(faqId);
    else symptomByAllowedFaq.set(faqId, symptom);
  }
}
for (const faqId of ambiguousFaqHandoffs) symptomByAllowedFaq.delete(faqId);

const eligibleCaseIdsFor = (symptom) => (symptom.case_ids ?? []).filter((id) => eligibleCaseById.has(id));
const officialModulesFor = (symptom) => officialModulesBySymptom.get(symptom.id) ?? [];
const officialModuleSummariesFor = (symptom) => officialModulesFor(symptom).map((module) => ({
  id: module.id,
  title: module.title,
  operation: module.operation,
  entrypoint: module.entrypoint,
  reference: module.reference,
  load_command: `node scripts/search-knowledge.mjs --kind self_repair_module --id ${module.id}`,
}));
const officialModuleSummariesForFaq = (faq, symptom) => officialModulesFor(symptom)
  .filter((module) => (module.faq_ids ?? []).includes(faq.id))
  .map((module) => ({
    id: module.id,
    title: module.title,
    operation: module.operation,
    entrypoint: module.entrypoint,
    reference: module.reference,
    load_command: `node scripts/search-knowledge.mjs --kind self_repair_module --id ${module.id}`,
  }));
const allowedFaqIdsFor = (symptom) => {
  const hasCase = eligibleCaseIdsFor(symptom).length > 0;
  return (symptom.allowed_faq_ids ?? []).filter((id) => hasCase || !faqById.get(id)?.repair_case_required);
};
const faqConditionsFor = (symptom) => Object.fromEntries(allowedFaqIdsFor(symptom)
  .filter((id) => symptom.faq_conditions?.[id])
  .map((id) => [id, symptom.faq_conditions[id]]));
const diagnosisHandoffFor = (faq) => {
  const symptom = symptomByAllowedFaq.get(faq.id);
  if (!symptom) return null;
  const hasCase = eligibleCaseIdsFor(symptom).length > 0;
  const modules = officialModuleSummariesForFaq(faq, symptom);
  const hasOfficialModule = modules.length > 0;
  return {
    mode: hasOfficialModule ? "offer_official_self_repair_module" : hasCase ? "diagnose_then_use_verified_case" : "read_only_diagnosis",
    user_prompt: hasOfficialModule
      ? "如果您现在正遇到这个问题，我可以调用 TeleAgent 自修复模块继续检查。进入后会先说明检查范围；如需创建备份或修改任何内容，我会再次征得您确认。要继续吗？"
      : "如果您现在正遇到这个问题，我可以继续帮您检查。检查阶段不会修改您的文件或电脑设置；如果后续需要尝试低风险操作，我会再说明并征得您确认。要继续吗？",
    load_command: `node scripts/search-knowledge.mjs --kind symptom --id ${symptom.id}`,
    ...(hasOfficialModule ? { official_modules: modules } : {}),
    repair_requires_separate_confirmation: true,
  };
};

if (requestedId) {
  const record = records.find((item) => item.id === requestedId);
  if (!record) {
    process.stdout.write(JSON.stringify({ results: [], reason: "id_not_found" }, null, 2));
    process.exit(0);
  }
  const { enabled, validity, ...content } = record;
  if (record.kind === "symptom") {
    content.case_ids = eligibleCaseIdsFor(record);
    content.has_verified_case = content.case_ids.length > 0;
    content.official_modules = officialModuleSummariesFor(record);
    content.has_official_module = content.official_modules.length > 0;
    content.module_load_commands = content.official_modules.map((module) => module.load_command);
    content.allowed_faq_ids = allowedFaqIdsFor(record);
    content.faq_conditions = faqConditionsFor(record);
  }
  if (record.kind === "faq" && record.repair_case_required) {
    const diagnosisHandoff = diagnosisHandoffFor(record);
    const { answer, repair_case_required, ...safeContent } = content;
    const result = diagnosisHandoff
      ? { ...safeContent, diagnosis_handoff: diagnosisHandoff, response_rule: gatedFaqDiagnosisOfferRule }
      : { ...safeContent, response_rule: gatedFaqDiagnosisOfferRule };
    process.stdout.write(JSON.stringify({ results: [result], reason: "exact_id_match" }, null, 2));
    process.exit(0);
  }
  const diagnosisHandoff = record.kind === "faq" ? diagnosisHandoffFor(record) : null;
  const rule = record.kind === "faq" ? (diagnosisHandoff ? faqDiagnosisOfferRule : faqResponseRule)
    : record.kind === "feature" ? featureResponseRule
      : record.kind === "symptom" ? symptomResponseRule
        : undefined;
  const result = rule
    ? { ...content, ...(diagnosisHandoff ? { diagnosis_handoff: diagnosisHandoff } : {}), response_rule: rule }
    : content;
  process.stdout.write(JSON.stringify({ results: [result], reason: "exact_id_match" }, null, 2));
  process.exit(0);
}

const queryText = normalize(query);
const querySpecificConcepts = specificConceptsFor(query);
const queryKeyGroups = keyGroupsFor(queryText);
const querySpecificity = specificityIdsForText(queryText);
// 泛化连接查询：排除“MCP 连接失败”“微信连接异常”等带强子系统限定的条目。
const genericConnection = /连接失败|连不上|无法连接|连接异常|网络异常/.test(queryText);
const definitionQuery = /是什么|什么是|含义|介绍|定义/.test(queryText);
const queryBigrams = ngrams(queryText);
const scoredRecords = records.map((record) => {
  const fields = [record.title, record.name, ...(record.questions ?? []), ...(record.aliases ?? []), ...(record.symptoms ?? [])].filter(Boolean);
  let score = 0;
  let lexicalTieBreak = 0;
  let matchedField = "";
  for (const field of fields) {
    const text = normalize(field);
    let direct = 0;
    if (text === queryText) direct = 1;
    else if (text.includes(queryText) || queryText.includes(text)) direct = 0.94;

    const fieldBigrams = ngrams(text);
    const lexicalScore = dice(queryBigrams, fieldBigrams) * 0.7 + overlap(queryBigrams, fieldBigrams) * 0.3;
    const fieldConcepts = conceptsFor(field);
    const fieldSpecificConcepts = specificConceptsFor(field);
    const specificMatches = intersectionSize(querySpecificConcepts, fieldSpecificConcepts);
    const specificCoverage = querySpecificConcepts.size ? specificMatches / querySpecificConcepts.size : 0;
    let conceptScore = 0;
    if (specificMatches && specificCoverage >= 0.5) {
      conceptScore = Math.min(0.62 + specificCoverage * 0.25 + Math.min(specificMatches, 2) * 0.05, 0.95);
    }
    const fieldScore = Math.max(direct, lexicalScore, conceptScore);
    if (fieldScore > score || (fieldScore === score && lexicalScore > lexicalTieBreak)) {
      score = fieldScore;
      lexicalTieBreak = lexicalScore;
      matchedField = field;
    }
  }
  return { record, score, lexicalTieBreak, matchedField, keyMatched: queryKeyGroups.length > 0 && matchesKeyGroups(record, queryKeyGroups) };
});
const filteredRecords = scoredRecords.filter(({ record }) => {
  if (!genericConnection || querySpecificity.size > 0) return true;
  return specificityIdsForRecord(record).size === 0;
});
const keyMatches = filteredRecords.filter((item) => item.keyMatched);
const specificityMatches = querySpecificity.size
  ? filteredRecords.filter(({ record }) => {
      const ids = specificityIdsForRecord(record);
      return [...querySpecificity].some((id) => ids.has(id));
    })
  : [];
const scored = (queryKeyGroups.length && keyMatches.length
  ? boostKeyItems(keyMatches, queryKeyGroups, definitionQuery)
  : queryKeyGroups.length && specificityMatches.length
    ? boostKeyItems(specificityMatches, queryKeyGroups, definitionQuery)
    : filteredRecords)
  .filter(({ score }) => score >= 0.62)
  .sort((a, b) => b.score - a.score || b.lexicalTieBreak - a.lexicalTieBreak || String(a.record.id).localeCompare(String(b.record.id)));

const highestScore = scored[0]?.score ?? 0;
const selected = scored
  .filter(({ score }) => highestScore >= 0.99 ? score >= 0.99 : highestScore - score <= 0.12)
  .slice(0, limit)
  .map(({ record, score, matchedField }) => {
    const common = { id: record.id, score: Number(score.toFixed(3)), kind: record.kind };
    if (record.kind === "faq") {
      const diagnosisHandoff = diagnosisHandoffFor(record);
      if (record.repair_case_required) return {
        ...common,
        title: record.title,
        matched_question: matchedField,
        category: record.category,
        diagnosis_handoff: diagnosisHandoff,
        response_rule: gatedFaqDiagnosisOfferRule,
      };
      return {
        ...common,
        title: record.title,
        matched_question: matchedField,
        answer: record.answer,
        category: record.category,
        ...(diagnosisHandoff ? { diagnosis_handoff: diagnosisHandoff, response_rule: faqDiagnosisOfferRule } : { response_rule: faqResponseRule }),
      };
    }
    if (record.kind === "faq_topic") return { ...common, title: record.title, matched_question: matchedField, children: record.children, category: record.category, next: "select_one_child_by_id_or_ask_one_clarifying_question" };
    if (record.kind === "feature") return { ...common, name: record.name, aliases: record.aliases, state: record.state, answer: record.answer, response_rule: featureResponseRule };
    if (record.kind === "symptom") return {
      ...common,
      title: record.title,
      questions: record.questions,
      category: record.category,
      case_ids: eligibleCaseIdsFor(record),
      has_verified_case: eligibleCaseIdsFor(record).length > 0,
      official_modules: officialModuleSummariesFor(record),
      has_official_module: officialModuleSummariesFor(record).length > 0,
      module_load_commands: officialModuleSummariesFor(record).map((module) => module.load_command),
      next: record.next,
      clarify_guidance: record.clarify_guidance,
      allowed_faq_ids: allowedFaqIdsFor(record),
      faq_conditions: faqConditionsFor(record),
      response_rule: symptomResponseRule,
    };
    const { enabled, validity, ...repairCase } = record;
    return { score: common.score, ...repairCase };
  });

process.stdout.write(JSON.stringify({ results: selected, reason: selected.length ? "matched" : "no_high_confidence_match" }, null, 2));
