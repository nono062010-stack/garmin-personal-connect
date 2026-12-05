import fixtures from "./fixtures.generated.json";
import {createHandler} from "./worker.mjs";

export default {fetch: createHandler(fixtures)};
