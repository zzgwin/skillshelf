#!/usr/bin/env node

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const knowledge = path.join(root, "knowledge");
const manifest = JSON.parse(fs.readFileSync(path.join(knowledge, "manifest.json"), "utf8"));
const files = {
  faq: "faq.jsonl",
  faq_topics: "faq-topics.jsonl",
  planned_features: "features.jsonl",
  symptom_index: "symptoms.jsonl",
  verified_self_repair_cases: "self-repair-cases.jsonl",
  official_self_repair_modules: "self-repair-modules.jsonl",
};
const byKind = {};
const byId = new Map();
for (const [countKey, file] of Object.entries(files)) {
  const records = fs.readFileSync(path.join(knowledge, file), "utf8")
    .split(/\r?\n/).filter(Boolean).map((line, index) => {
      try { return JSON.parse(line); }
      catch (error) { throw new Error(`${file}:${index + 1}: ${error.message}`); }
    });
  if (records.length !== manifest.counts[countKey]) throw new Error(`${file}: manifest count mismatch`);
  byKind[countKey] = records;
  for (const record of records) {
    if (!record.id) throw new Error(`${file}: record without id`);
    if (byId.has(record.id)) throw new Error(`duplicate id: ${record.id}`);
    byId.set(record.id, record);
  }
}

const normalizedQuestion = (value) => String(value ?? "").toLowerCase().replace(/[\s，。！？、,.!?：:；;（）()【】\[\]"'“”‘’《》<>_-]/g, "");
const questionOwner = new Map();
for (const faq of byKind.faq.filter((record) => record.enabled !== false)) {
  for (const question of faq.questions ?? []) {
    const key = normalizedQuestion(question);
    if (questionOwner.has(key) && questionOwner.get(key) !== faq.id) throw new Error(`duplicate FAQ question: ${faq.id} / ${questionOwner.get(key)}`);
    questionOwner.set(key, faq.id);
  }
}

const faqHandoffOwner = new Map();
for (const symptom of byKind.symptom_index.filter((record) => record.enabled !== false)) {
  for (const faqId of symptom.allowed_faq_ids ?? []) {
    const faq = byId.get(faqId);
    if (!faq || faq.kind !== "faq" || faq.enabled === false) throw new Error(`${symptom.id}: invalid allowed FAQ ${faqId}`);
    if (faqHandoffOwner.has(faqId)) throw new Error(`${faqId}: mapped by multiple symptoms`);
    faqHandoffOwner.set(faqId, symptom.id);
  }
  for (const caseId of symptom.case_ids ?? []) {
    const repairCase = byId.get(caseId);
    if (!repairCase || repairCase.kind !== "self_repair" || repairCase.enabled === false || repairCase.case_status !== "verified") throw new Error(`${symptom.id}: invalid repair case ${caseId}`);
  }
}
for (const faq of byKind.faq.filter((record) => record.repair_case_required)) {
  if (!faqHandoffOwner.has(faq.id)) throw new Error(`${faq.id}: gated repair FAQ lacks a symptom handoff`);
}
for (const repairCase of byKind.verified_self_repair_cases) {
  for (const action of repairCase.actions ?? []) {
    if (action.execution_mode === "agent_official_script_after_confirmation") {
      if (!action.script_path || !fs.existsSync(path.join(root, action.script_path))) throw new Error(`${repairCase.id}: missing official script ${action.script_path ?? ""}`);
    }
    if (!action.user_warning) throw new Error(`${repairCase.id}: action lacks user_warning`);
  }
}
for (const module of byKind.official_self_repair_modules) {
  if (module.kind !== "self_repair_module") throw new Error(`${module.id}: invalid module kind`);
  if (!Array.isArray(module.symptom_ids) || module.symptom_ids.length === 0) throw new Error(`${module.id}: no symptom mapping`);
  for (const symptomId of module.symptom_ids) {
    const symptom = byId.get(symptomId);
    if (!symptom || symptom.kind !== "symptom" || symptom.enabled === false) throw new Error(`${module.id}: invalid symptom ${symptomId}`);
  }
  for (const faqId of module.faq_ids ?? []) {
    const faq = byId.get(faqId);
    if (!faq || faq.kind !== "faq" || faq.enabled === false) throw new Error(`${module.id}: invalid FAQ ${faqId}`);
    const owner = byKind.symptom_index.find((symptom) => (symptom.allowed_faq_ids ?? []).includes(faqId));
    if (!owner || !module.symptom_ids.includes(owner.id)) throw new Error(`${module.id}: FAQ ${faqId} is not owned by a mapped symptom`);
  }
  for (const resource of [module.entrypoint, module.reference, ...(module.diagnostic_scripts ?? []), ...(module.repair_scripts ?? [])]) {
    if (!resource || !fs.existsSync(path.join(root, resource))) throw new Error(`${module.id}: missing resource ${resource ?? ""}`);
  }
}
console.log(JSON.stringify({ status: "passed", counts: manifest.counts }, null, 2));
