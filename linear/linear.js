// linear.js - the fixed linear steps after stacking. Started by linear.py:
//
//   PixInsight -n --automation-mode --force-exit -r=<this file>,job=<job file>
//
// The job file (JSON) names the master lights, the output folder and the settings.
// Every step is recorded in the result file, so linear.py can report what happened:
// PixInsight's own exit code is always 0.
(function () {

function argument(name) {
   for (var i = 0; i < jsArguments.length; ++i) {
      var a = String(jsArguments[i]);
      if (a.indexOf(name + "=") == 0)
         return a.substring(name.length + 1);
   }
   return null;
}

// Another program reading the file can make a write fail for a moment: try again.
function writeText(path, text) {
   for (var k = 0; k < 20; ++k) {
      try { File.writeTextFile(path, text); return; }
      catch (e) { try { msleep(500); } catch (e2) {} }
   }
}

var job = JSON.parse(File.readTextFile(argument("job")));
var TMP = job.tmp + "/", LINES = [];
var RES = { finished: false, error: null, steps: [], outputs: [] };

function log(s) {
   LINES.push((new Date).toISOString().substring(11, 19) + " " + s);
   writeText(job.log, LINES.join("\n") + "\n");
}
function writeResult() { writeText(job.result, JSON.stringify(RES, null, 1)); }

function step(name, fn) {
   var rec = { name: name, ok: false, seconds: 0, note: "" }, t = Date.now();
   log(name + ": start");
   try { rec.note = fn() || ""; rec.ok = true; }
   catch (e) { rec.note = String(e); }
   rec.seconds = Math.round((Date.now() - t) / 1000);
   RES.steps.push(rec);
   log(name + ": " + (rec.ok ? "ok" : "FAILED") + ", " + rec.seconds + " s" + (rec.note ? ", " + rec.note : ""));
   writeResult();
   return rec.ok;
}

function ids() { return ImageWindow.windows.map(function (w) { return w.mainView.id; }); }
function newWindows(before) { return ImageWindow.windows.filter(function (w) { return before.indexOf(w.mainView.id) < 0; }); }
function run(P, view, what) { if (!P.executeOn(view)) throw new Error(what + " did not run"); }

function channelStats(img) {
   var med = [], mad = [];
   for (var c = 0; c < img.numberOfChannels; ++c) {
      img.selectedChannel = c;
      med.push(img.median()); mad.push(img.MAD());
   }
   img.resetSelections();
   return { median: med, mad: mad };
}

function save(win, file, kind) {
   var path = TMP + file;
   win.saveAs(path, false, false, false, false);
   if (!File.exists(path))
      throw new Error("could not write " + file);
   var img = win.mainView.image, s = channelStats(img);
   RES.outputs.push({ file: file, kind: kind, width: img.width, height: img.height, channels: img.numberOfChannels,
                      median: s.median, mad: s.mad, solved: win.hasAstrometricSolution });
}

// Stretch for the previews only, like an automatic screen stretch: black point 2.8 sigma under the
// background, midtones so the background lands on job.previewBackground. Returns the values used.
function stretchValues(img, linked) {
   var s = channelStats(img), v = [], n = img.numberOfChannels;
   function one(med, mad) {
      var c0 = Math.max(0, med - 2.8 * 1.4826 * mad), x = (med - c0) / (1 - c0);
      return [c0, x > 0 ? Math.mtf(job.previewBackground, x) : 0.5];
   }
   if (n == 1 || linked) {
      var med = 0, mad = 0;
      for (var c = 0; c < n; ++c) { med += s.median[c] / n; mad += s.mad[c] / n; }
      var a = one(med, mad);
      for (c = 0; c < n; ++c) v.push(a);
   } else
      for (c = 0; c < n; ++c) v.push(one(s.median[c], s.mad[c]));
   return v;
}

function preview(win, file, linked, values) {
   var img = win.mainView.image;
   var p = new ImageWindow(img.width, img.height, img.numberOfChannels, 32, true, img.isColor, "preview");
   try {
      p.mainView.beginProcess();
      p.mainView.image.assign(img);
      p.mainView.endProcess();
      var R = new IntegerResample; R.zoomFactor = -job.previewScale; run(R, p.mainView, "IntegerResample");
      var v = values || stretchValues(p.mainView.image, linked), id = [0, 0.5, 1, 0, 1];
      var H = new HistogramTransformation;
      H.H = img.isColor ? [[v[0][0], v[0][1], 1, 0, 1], [v[1][0], v[1][1], 1, 0, 1], [v[2][0], v[2][1], 1, 0, 1], id, id]
                        : [id, id, id, [v[0][0], v[0][1], 1, 0, 1], id];
      run(H, p.mainView, "HistogramTransformation");
      p.saveAs(TMP + file, false, false, false, false);
      if (File.exists(TMP + file))
         RES.outputs.push({ file: file, kind: "preview" });
      return v;
   } finally {
      p.forceClose();
   }
}

// Run fn and return what it printed on PixInsight's console, as plain text.
function captured(fn) {
   var text = "";
   try { console.beginLog(); } catch (e) { fn(); return ""; }
   try { fn(); }
   finally {
      try {
         var r = console.endLog();
         text = typeof r == "string" ? r : r.utf8ToString ? r.utf8ToString() : r.toString();
      } catch (e) {}
   }
   return String(text).replace(/<[^>]*>/g, "").replace(/\x1b\[[0-9;]*[A-Za-z]/g, "").replace(/&nbsp;/g, " ").replace(/\r/g, "");
}

function spcc(view, c) {
   var P = new SpectrophotometricColorCalibration;
   P.applyCalibration = true;
   P.narrowbandMode = !!c.narrowband;
   P.narrowbandOptimizeStars = false;
   P.whiteReferenceSpectrum = c.white.data; P.whiteReferenceName = c.white.name;
   P.deviceQECurve = c.qe.data; P.deviceQECurveName = c.qe.name;
   if (c.narrowband) {
      P.redFilterWavelength = c.wavelength[0]; P.redFilterBandwidth = c.bandwidth[0];
      P.greenFilterWavelength = c.wavelength[1]; P.greenFilterBandwidth = c.bandwidth[1];
      P.blueFilterWavelength = c.wavelength[2]; P.blueFilterBandwidth = c.bandwidth[2];
   } else {
      P.redFilterTrCurve = c.curves[0].data; P.redFilterName = c.curves[0].name;
      P.greenFilterTrCurve = c.curves[1].data; P.greenFilterName = c.curves[1].name;
      P.blueFilterTrCurve = c.curves[2].data; P.blueFilterName = c.curves[2].name;
   }
   P.neutralizeBackground = true;
   P.generateGraphs = false; P.generateStarMaps = false; P.generateTextFiles = false;
   var text = captured(function () { run(P, view, "SPCC"); });
   // keep SPCC's own report, and put its white balance factors in the step's note
   var note = "";
   try {
      if (text.length) {
         writeText(TMP + c.name + "_spcc.txt", text);
         RES.outputs.push({ file: c.name + "_spcc.txt", kind: "log" });
      }
      var i = text.search(/white balance factors/i);
      if (i >= 0) {
         var n = text.substring(i).split("\n").slice(1, 4).join(" ").match(/-?\d+\.\d+(e[-+]?\d+)?/gi);
         if (n && n.length >= 3) note = "white balance R " + n[0] + ", G " + n[1] + ", B " + n[2];
      }
   } catch (e) {}
   return note;
}

// One colour image: combine three masters, calibrate the colour, then take the stars out.
function colour(c, wins) {
   var win = null, name = c.name, ok;
   ok = step(name + ": combine " + c.channels.join(", "), function () {
      var src = c.channels.map(function (f) {
         if (!wins[f]) throw new Error("no corrected master for filter " + f);
         return wins[f];
      });
      for (var i = 1; i < 3; ++i)
         if (src[i].mainView.image.width != src[0].mainView.image.width || src[i].mainView.image.height != src[0].mainView.image.height)
            throw new Error("the masters differ in size (" + c.channels[0] + " and " + c.channels[i] + "): use the autocrop masters of one WBPP run");
      var before = ids(), C = new ChannelCombination;
      C.colorSpace = 0;       // RGB
      C.channels = [[true, src[0].mainView.id], [true, src[1].mainView.id], [true, src[2].mainView.id]];
      if (!C.executeGlobal()) throw new Error("ChannelCombination did not run");
      win = newWindows(before)[0];
      if (!win) throw new Error("ChannelCombination made no image");
      win.mainView.id = "c_" + name.replace(/[^A-Za-z0-9_]/g, "_");     // a view id takes no other characters
      if (!win.hasAstrometricSolution)
         try { win.copyAstrometricSolution(src[0]); } catch (e) {}
      if (!win.hasAstrometricSolution) throw new Error("the combined image has no astrometric solution: SPCC needs plate-solved masters");
   });
   ok = ok && step(name + ": SPCC" + (c.narrowband ? " narrowband " + c.wavelength.join("/") + " nm, " + c.bandwidth.join("/") + " nm wide"
                                                    : " with " + c.curves.map(function (x) { return x.name; }).join(", ")), function () {
      var note = spcc(win.mainView, c);
      save(win, name + ".xisf", "colour");
      return note;
   });
   var values = null;
   if (ok) step(name + ": preview", function () { values = preview(win, "preview/" + name + ".jpg", !c.narrowband); });
   if (ok && c.stars == "remove")
      ok = step(name + ": remove stars", function () {
         var before = ids(), S = new StarXTerminator;
         S.output_stars = false; S.unscreen = false;
         run(S, win.mainView, "StarXTerminator");
         newWindows(before).forEach(function (w) { w.forceClose(); });
         save(win, name + "_starless.xisf", "starless");
         try { preview(win, "preview/" + name + "_starless.jpg", false); } catch (e) { log("preview: " + e); }
      });
   if (ok && c.stars == "extract")
      ok = step(name + ": extract stars", function () {
         var before = ids(), S = new StarXTerminator;
         S.output_stars = true; S.unscreen = false;
         run(S, win.mainView, "StarXTerminator");
         var stars = newWindows(before)[0];
         if (!stars) throw new Error("StarXTerminator made no stars image");
         try {
            save(stars, name + "_stars.xisf", "stars");
            // same stretch as the image the stars came from, without its black point
            if (values) try { preview(stars, "preview/" + name + "_stars.jpg", true, values.map(function (v) { return [0, v[1]]; })); } catch (e) { log("preview: " + e); }
         } finally { stars.forceClose(); }
      });
   if (win) win.forceClose();
   return ok;
}

try {
   if (!File.directoryExists(TMP + "preview")) File.createDirectory(TMP + "preview", true);
   log("PixInsight " + coreVersionMajor + "." + coreVersionMinor + "." + coreVersionRelease + ", " + job.masters.length + " masters");
   var wins = {};
   job.masters.forEach(function (m) {
      step(m.filter + ": BlurXTerminator, correct only", function () {
         var w = ImageWindow.open(m.path);
         if (!w.length) throw new Error("could not open " + m.path);
         for (var i = 1; i < w.length; ++i) w[i].forceClose();
         w = w[0]; w.mainView.id = "m_" + m.filter;
         var B = new BlurXTerminator;
         B.correct_only = true;
         run(B, w.mainView, "BlurXTerminator");
         save(w, m.file, "master");
         wins[m.filter] = w;
         try { preview(w, "preview/" + m.file.replace(/\.xisf$/, ".jpg"), true); } catch (e) { log("preview: " + e); }
         return w.mainView.image.width + " x " + w.mainView.image.height + (w.hasAstrometricSolution ? "" : ", NOT plate-solved");
      });
   });
   job.colour.forEach(function (c) { colour(c, wins); });
   ImageWindow.windows.forEach(function (w) { w.forceClose(); });
   RES.finished = true;
} catch (e) {
   RES.error = String(e);
   log("stopped: " + e);
}
writeResult();
log("done");

})();
