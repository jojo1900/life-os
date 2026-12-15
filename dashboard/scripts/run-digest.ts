import { generateDailyDigest } from "../server/digest.js";
import type { DigestProvider } from "../shared/types.js";

async function main() {
  const args = process.argv.slice(2);
  let dateArg: string | undefined;
  let providerArg: DigestProvider | undefined;

  for (let i = 0; i < args.length; i++) {
    if (args[i] === "--provider" && args[i + 1]) {
      providerArg = args[i + 1] as DigestProvider;
      i += 1;
    } else if (/^\d{4}-\d{2}-\d{2}$/.test(args[i])) {
      dateArg = args[i];
    }
  }

  const payload = await generateDailyDigest(dateArg, providerArg);
  console.log(
    `[life-os-digest] Generated ${payload.items.length} items for ${payload.date} (provider=${payload.selectedProvider}) -> ${payload.lastRun?.markdownPath}`
  );
  if (payload.lastRun?.notes) {
    console.log(`[life-os-digest] ${payload.lastRun.notes}`);
  }
}

main().catch((err) => {
  console.error("[life-os-digest] Failed:", err);
  process.exit(1);
});
