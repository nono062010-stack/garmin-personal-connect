import fixtures from "./runtime.generated.json";
import {createHandler} from "./worker.mjs";

const handle = createHandler(fixtures);
let seenInvocation = false;

export default {
  async fetch(request, env) {
    const first = !seenInvocation;
    seenInvocation = true;
    const response = await handle(request, env);
    if (env.FIXTURE_BENCHMARK === "isolated") {
      response.headers.set("X-Fixture-Isolate-State", first ? "first" : "reused");
    }
    return response;
  },
};
