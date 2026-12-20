import sharp from "sharp";
import fs from "fs";

const logo = fs.readFileSync("assets/logo.svg");
const bg = "#06210f";

async function flat(size, pad) {
  const inner = await sharp(logo, { density: 600 }).resize(Math.round(size * pad)).png().toBuffer();
  return sharp({ create: { width: size, height: size, channels: 4, background: bg } })
    .composite([{ input: inner, gravity: "center" }])
    .png();
}

await (await flat(1024, 0.8)).toFile("assets/icon-only.png");

const fg = await sharp(logo, { density: 600 }).resize(640).png().toBuffer();
await sharp(fg)
  .extend({ top: 192, bottom: 192, left: 192, right: 192, background: { r: 0, g: 0, b: 0, alpha: 0 } })
  .png()
  .toFile("assets/icon-foreground.png");

await sharp({ create: { width: 1024, height: 1024, channels: 4, background: bg } }).png().toFile("assets/icon-background.png");

for (const n of ["splash", "splash-dark"]) await (await flat(2732, 0.28)).toFile(`assets/${n}.png`);
console.log("assets ready");
