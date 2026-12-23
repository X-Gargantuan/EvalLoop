export type RunRecord = Record<string, any>;

export const dimensionLabels: Record<string, string> = {
  DB: "数据库状态",
  COMMUNICATE: "必要沟通",
  NL_ASSERTION: "自然语言断言",
  ENV_ASSERTION: "环境断言",
  ACTION: "指定操作",
};

export function evaluationStatus(run: RunRecord) {
  const reward = run.reward_info?.reward;
  if (typeof reward !== "number" || !Number.isFinite(reward)) return "unscored";
  return Math.abs(reward - 1) < 1e-6 ? "passed" : "failed";
}

export function failedDimensions(run: RunRecord): string[] {
  const reward = run.reward_info || {};
  return (reward.reward_basis || []).filter((key: string) => {
    const score = reward.reward_breakdown?.[key];
    return typeof score === "number" && Math.abs(score - 1) >= 1e-6;
  });
}

export function failureReason(run: RunRecord): string {
  const reward = run.reward_info || {};
  const dimensions = failedDimensions(run);
  const reasons: string[] = [];
  if (dimensions.includes("DB")) reasons.push("最终数据库状态与参考结果不一致");
  for (const [key, field] of [
    ["NL_ASSERTION", "nl_assertions"],
    ["COMMUNICATE", "communicate_checks"],
    ["ENV_ASSERTION", "env_assertions"],
    ["ACTION", "action_checks"],
  ]) {
    if (!dimensions.includes(key)) continue;
    for (const check of reward[field] || []) {
      if (check.met === false || check.action_match === false ||
          check.communicate_match === false || check.env_assertion_met === false) {
        reasons.push(check.justification || check.reason ||
          check.nl_assertion || check.info || dimensionLabels[key]);
      }
    }
  }
  return reasons.join("；") || "总奖励未通过，源结果未提供更具体的失败解释，请查看原始评分。";
}
