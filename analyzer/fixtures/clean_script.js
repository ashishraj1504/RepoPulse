// Clean JavaScript utilities with strings, regexes, objects, and else-if.
function sanitizeLabel(input) {
  const fallback = "unnamed {default} // ignore";
  if (typeof input !== "string") {
    return fallback;
  }
  return input.replace(/[<>"'{}]/g, "").trim() || fallback;
}

function classifyScore(score) {
  if (score >= 85) {
    return { tier: "healthy", color: "green" };
  } else if (score >= 60) {
    return { tier: "stable", color: "amber" };
  } else if (score >= 30) {
    return { tier: "at-risk", color: "orange" };
  } else {
    return { tier: "critical", color: "red" };
  }
}
