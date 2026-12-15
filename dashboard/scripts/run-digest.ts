import { generateDailyDigest } from "../server/digest.js";

async function main() {
  const dateArg = process.argv[2];
  const payload = await generateDailyDigest(dateArg);
  console.log(
    `[life-os-digest] Generated ${payload.items.length} items for ${payload.date} -> ${payload.lastRun?.markdownPath}`
  );
  if (payload.lastRun?.notes) {
    console.log(`[life-os-digest] ${payload.lastRun.notes}`);
  }
}

main().catch((err) => {
  console.error("[life-os-digest] Failed:", err);
  process.exit(1);
});
