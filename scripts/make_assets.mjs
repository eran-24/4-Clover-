import sharp from "sharp";
import fs from "fs";
const logo = fs.readFileSync("assets/logo.svg");
const bg = "#06210f";
const flat = (size, pad) => sharp({create:{width:size,height:size,channels:4,background:bg}})
  .composite([{input: await sharp(logo).resize(Math.round(size*pad)).png().toBuffer(), gravity:"center"}]).png();
await (await flat(1024,0.8)).toFile("assets/icon-only.png");
await sharp(logo).resize(Math.round(1024*0.62)).extend({top:200,bottom:200,left:200,right:200,background:{r:0,g:0,b:0,alpha:0}}).resize(1024,1024).png().toFile("assets/icon-foreground.png");
await sharp({create:{width:1024,height:1024,channels:4,background:bg}}).png().toFile("assets/icon-background.png");
for (const n of ["splash","splash-dark"]) await (await flat(2732,0.28)).toFile(`assets/${n}.png`);
console.log("assets ready");
