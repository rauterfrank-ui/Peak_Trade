// One bounded public subscription. Only a complete sample is released to the parent.
const socket = new WebSocket("wss://wseea.okx.com/ws/v5/public");
const arg = { channel: "mark-price", instId: "ETH-USDT-SWAP" };
const count = Number(process.argv[2]);
const rows = [];
let subscribed = false;
let complete = false;
let timer;
function fail(reason) {
  console.error(JSON.stringify({ reason, received: rows.length, last: rows.at(-1)?.utc }));
  process.exit(1);
}
function deadline(ms) {
  clearTimeout(timer);
  timer = setTimeout(() => fail("receive timeout"), ms);
}
deadline(10000);
socket.onopen = () => socket.send(JSON.stringify({ op: "subscribe", args: [arg] }));
socket.onmessage = ({ data }) => {
  const utc = new Date().toISOString();
  const mono = String(process.hrtime.bigint());
  const message = JSON.parse(data);
  if (message.arg?.channel !== arg.channel || message.arg?.instId !== arg.instId)
    return fail("unexpected subscription");
  if (message.event === "subscribe" && !subscribed) {
    subscribed = true;
    deadline(2000);
    return;
  }
  if (!subscribed || message.event) return fail("unexpected message");
  if (complete) return;
  rows.push({ utc, mono, raw: data });
  if (rows.length === count) {
    complete = true;
    socket.close();
  }
  deadline(2000);
};
socket.onerror = () => fail("socket error");
socket.onclose = () => {
  clearTimeout(timer);
  if (!complete) return fail("disconnected");
  process.stdout.write(JSON.stringify(rows));
};
