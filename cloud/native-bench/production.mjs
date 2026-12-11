import fixtures from "./runtime.generated.json";
import {createHandler} from "./worker.mjs";

export default {
  fetch: createHandler(fixtures, undefined, undefined, undefined, true),
};
