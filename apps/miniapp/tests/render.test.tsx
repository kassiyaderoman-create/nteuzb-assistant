import { test } from "node:test";
import assert from "node:assert/strict";
import { renderToString } from "react-dom/server";
import { Chips, Empty, ErrorState, Pager, RankBadge } from "../src/components/ui";
import { ApiError } from "../src/api";

test("shared UI pieces render accessible markup", () => {
  const chips = renderToString(<Chips label="Daraja" options={[{id: "", label: "Barchasi"}, {id: "S", label: "S"}]} value="S" onChange={() => undefined} />);
  assert.match(chips, /role="group" aria-label="Daraja"/);
  assert.match(chips, /aria-pressed="true"[^>]*>S</);
  const error = renderToString(<ErrorState error={new ApiError(503, "x", "Kontent hozircha mavjud emas.")} retry={() => undefined} />);
  assert.match(error, /role="alert"/);
  assert.match(error, /Kontent hozircha mavjud emas\./);
  assert.match(error, /Qayta urinish/);
  assert.equal(renderToString(<Pager page={1} pages={1} onPage={() => undefined} />), "");
  assert.match(renderToString(<Pager page={2} pages={3} onPage={() => undefined} />), /2(<!-- -->)? \/ (<!-- -->)?3/);
  assert.match(renderToString(<RankBadge rank="S" />), /rank-s/);
  assert.match(renderToString(<Empty title="<b>x</b>" />), /&lt;b&gt;x&lt;\/b&gt;/, "text is escaped");
});
