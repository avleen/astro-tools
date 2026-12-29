// Checks the measuring code of NarrowbandFilterWidth.js outside PixInsight, with Node.js:
//
//    node engine_check.js
//
// The script is loaded with its preprocessor lines blanked and PixInsight's globals stubbed, so only
// code that needs no PixInsight object runs: star matching, flux ratios, the width calculation, the
// choice of subs and header parsing. Star lists are made up; no image is read. The dialog is not covered.

const fs = require( "fs" ), vm = require( "vm" ), path = require( "path" );
function load( scriptPath )
{
   let out = [], cont = false;
   for ( const l of fs.readFileSync( scriptPath, "utf8" ).split( "\n" ) )
   {
      if ( cont || l.startsWith( "#" ) ) { cont = l.trimEnd().endsWith( "\\" ); out.push( "//" ); }
      else out.push( l );
   }
   let src = out.join( "\n" ).replace( /\nnfw_main\(\);\s*$/, "\n" );
   function format( f )
   {
      let a = Array.prototype.slice.call( arguments, 1 ), i = 0;
      return f.replace( /%(-?)(\d*)(?:\.(\d+))?([dsfg%])/g, function( m, left, width, prec, t )
      {
         if ( t == "%" ) return "%";
         let v = a[i++], s;
         if ( t == "d" ) s = String( Math.round( v ) );
         else if ( t == "s" ) s = String( v );
         else if ( t == "f" ) s = Number( v ).toFixed( prec == null ? 6 : +prec );
         else s = Number( v ).toPrecision( prec == null ? 6 : +prec ).replace( /\.?0+$/, "" );
         width = +width || 0;
         while ( s.length < width ) s = left ? s + " " : " " + s;
         return s;
      } );
   }
   const File = { extractName: p => p.replace( /\\/g, "/" ).split( "/" ).pop().replace( /\.[^.]*$/, "" ) };
   const ctx = { format, File, console: { abortRequested: false }, processEvents: () => {}, Dialog: function() {}, print: console.log,
                 ColorSpace_Gray: 0, SampleType_Real: 0, jsArguments: [] };
   vm.createContext( ctx );
   vm.runInContext( src + "\nthis.E = { nfw_register, NFWIndex, nfw_assignKeys, nfw_analyse, nfw_combine, NFWModel, nfw_curve, nfw_choose, nfw_groupFields, nfw_starRatio, nfw_completePart, nfw_coverage, nfw_rankSubs, nfw_canonical, nfw_night, nfw_median, nfw_affine, nfw_extinction, nfw_photons, nfw_run, NFW, nfw_sexagesimal, nfw_subPairs };", ctx );
   return ctx;
}

const ctx = load( process.argv[2] || path.join( __dirname, "..", "NarrowbandFilterWidth.js" ) ), E = ctx.E, NFW = E.NFW;
let seed = 12345;
function rnd() { seed = ( seed*1664525 + 1013904223 ) >>> 0; return seed/4294967296; }
function gauss() { return Math.sqrt( -2*Math.log( rnd() + 1e-12 ) )*Math.cos( 2*Math.PI*rnd() ); }
let failed = 0;
function check( name, ok, detail ) { console.log( ( ok ? "ok   " : "FAIL " ) + name + ( detail ? "  " + detail : "" ) ); if ( !ok ) ++failed; }

// a sky of stars on a plane larger than the frame
const W = 3000, H = 2000, sky = [];
for ( let i = 0; i < 9000; ++i )
   sky.push( { x: -800 + rnd()*( W + 1600 ), y: -800 + rnd()*( H + 1600 ), mag: 8 + 8*Math.pow( rnd(), 0.35 ), colour: 0.25*gauss() } );

// one sub: rotation (deg) about the frame centre, shift, zero point per filter, limiting magnitude, throughput
function sub( filter, night, rotDeg, dx, dy, rate, limit, X, clear )
{
   const a = rotDeg*Math.PI/180, co = Math.cos( a ), si = Math.sin( a ), stars = [];
   for ( const s of sky )
   {
      const px = s.x - W/2, py = s.y - H/2;
      const x = W/2 + co*px - si*py + dx + 0.05*gauss(), y = H/2 + si*px + co*py + dy + 0.05*gauss();
      if ( x < 25 || y < 25 || x > W - 25 || y > H - 25 ) continue;
      const blue = "BGO".indexOf( filter ) >= 0 ? 1 : 0;
      const f = rate( s )*Math.pow( 10, -0.4*( s.mag + ( blue ? s.colour : -s.colour ) ) )*( clear || 1 );
      if ( -2.5*Math.log10( f ) > limit ) continue;
      stars.push( { x, y, f: f*( 1 + 0.01*gauss() ), sat: f > 1e-3*200 } );
   }
   stars.sort( ( p, q ) => q.f - p.f );
   return { path: filter + "-" + night + ".xisf", filter, night, X, exp: 1, scale: 1, n: stars.length, width: W, height: H, fwhm: 3, aperture: 6,
            x: Float64Array.from( stars, s => s.x ), y: Float64Array.from( stars, s => s.y ), flux: Float64Array.from( stars, s => s.f ), sat: stars.map( s => s.sat ) };
}

// model: box filters, flat QE
function box( lo, hi ) { return E.nfw_curve( [[lo - 1, 0], [lo, 1], [hi, 1], [hi + 1, 0]] ); }
const curves = { R: box( 590, 690 ), G: box( 495, 575 ), B: box( 400, 500 ) };
const qe = E.nfw_curve( [[340, 0.8], [800, 0.8]] );
const model = new E.NFWModel( curves, qe );
const T = 5200, TRUE = { H: 3.3, O: 4.1, S: 4.6 };
function rateOf( filter, X )
{
   const v = 1e6*( NFW.NARROW.indexOf( filter ) >= 0 ? TRUE[filter]*model.line( filter, T, X ) : model.broad( filter, T, X ) );
   return function() { return v; };
}
// scale so fluxes are sensible: use ratios only, so any common factor works
function make( filter, night, rot, dx, dy, limit, X, clear ) { return sub( filter, night, rot, dx, dy, rateOf( filter, X ), limit, X, clear ); }

// --- star matching
const ref = make( "R", "n1", 0, 0, 0, 99, 1.1 );
for ( const c of [[0, 12, -7], [0.3, 40, 25], [180, -30, 18], [179.6, 5, 60], [37, 100, -80], [-90, 0, 0]] )
{
   const s = make( "O", "n1", c[0], c[1], c[2], 99, 1.1 );
   const t = E.nfw_register( s, ref );
   let ok = !t.fail;
   if ( ok )
   {
      const got = Math.atan2( t.map[3], t.map[0] )*180/Math.PI;
      let d = got + c[0]; d -= 360*Math.round( d/360 );
      ok = Math.abs( d ) < 0.02 && t.rms < 0.5;
   }
   check( "register rotation " + c[0] + " shift " + c[1] + "," + c[2], ok, t.fail ? t.fail : t.stars + " stars, rms " + t.rms.toFixed( 2 ) );
}
{
   const other = { ...make( "O", "n1", 0, 0, 0, 99, 1.1 ) };
   other.x = Float64Array.from( other.x, () => rnd()*W ); other.y = Float64Array.from( other.y, () => rnd()*H );
   const t = E.nfw_register( other, ref );
   check( "register refuses a different field", !!t.fail, t.fail || "" );
}

// --- widths
function analyse( subs, teff )
{
   let best = subs[0];
   for ( const s of subs ) if ( s.n > best.n ) best = s;
   const idx = new E.NFWIndex( best.x, best.y, best.n, 32 ), usable = [];
   for ( const s of subs )
   {
      if ( s === best ) { s.map = [1, 0, 0, 0, 1, 0]; s.inverse = [1, 0, 0, 0, 1, 0]; }
      else { const t = E.nfw_register( s, best ); if ( t.fail ) { console.log( "   not matched: " + s.path + " " + t.fail ); continue; } s.map = t.map; s.inverse = t.inverse; }
      E.nfw_assignKeys( s, best, idx, s.scale );
      usable.push( s );
   }
   const log = [];
   const a = E.nfw_analyse( usable, model, best, teff || 0, l => log.push( l ) );
   a.log = log;
   return a;
}
function width( a, nb, refk ) { const e = a.estimates.filter( e => e.nb == nb && e.ref == refk )[0]; return e ? e.width : NaN; }
function near( v, want, tol ) { return Math.abs( v/want - 1 ) < tol; }

{
   // all seven-ish filters on one night, dithered, narrowband deeper in red stars
   const subs = [make( "R", "n1", 0, 0, 0, 99, 1.10 ), make( "G", "n1", 0, 14, -9, 99, 1.12 ), make( "B", "n1", 0, -20, 11, 99, 1.14 ),
                 make( "H", "n1", 0, 31, 22, 99, 1.20 ), make( "O", "n1", 180, -12, 40, 99, 1.25 ), make( "S", "n1", 0, 8, 8, 99, 1.30 )];
   const a = analyse( subs );
   check( "star colour fitted", a.fitted && Math.abs( a.teff - T ) < 60, a.teff.toFixed( 0 ) + " K, rms " + a.rms.toFixed( 3 ) );
   check( "H against R", near( width( a, "H", "R" ), 3.3, 0.02 ), width( a, "H", "R" ).toFixed( 3 ) );
   check( "S against R", near( width( a, "S", "R" ), 4.6, 0.02 ), width( a, "S", "R" ).toFixed( 3 ) );
   check( "O against G", near( width( a, "O", "G" ), 4.1, 0.02 ), width( a, "O", "G" ).toFixed( 3 ) );
   check( "O against B", near( width( a, "O", "B" ), 4.1, 0.02 ), width( a, "O", "B" ).toFixed( 3 ) );
   check( "H not compared with G or B", a.estimates.filter( e => e.nb == "H" ).length == 1 );
   check( "all same night", a.estimates.every( e => e.same ) );
}
{
   // a shallow narrowband sub and a deep broadband sub: the faint end is cut where the shallow sub stops
   const subs = [make( "R", "n1", 0, 0, 0, 99, 1.1 ), make( "H", "n1", 0, 5, 5, 99, 1.1 )];
   // cut the H sub at a flux limit, which keeps stars that are bright in H
   const hsub = subs[1], keep = [];
   const cut = Array.from( hsub.flux ).sort( ( p, q ) => q - p )[Math.floor( hsub.n*0.4 )];
   for ( let i = 0; i < hsub.n; ++i ) if ( hsub.flux[i] >= cut ) keep.push( i );
   hsub.x = Float64Array.from( keep, i => hsub.x[i] ); hsub.y = Float64Array.from( keep, i => hsub.y[i] );
   hsub.flux = Float64Array.from( keep, i => hsub.flux[i] ); hsub.sat = keep.map( i => hsub.sat[i] ); hsub.n = keep.length;
   const a = analyse( subs, T );
   check( "shallow narrowband sub", near( width( a, "H", "R" ), 3.3, 0.02 ), width( a, "H", "R" ).toFixed( 3 ) );
}
{
   // one broadband filter: the star colour is assumed
   const a = analyse( [make( "R", "n1", 0, 0, 0, 99, 1.1 ), make( "S", "n1", 0, 3, 3, 99, 1.1 )] );
   check( "one broadband filter assumes 5750 K", !a.fitted && a.teff == 5750 && near( width( a, "S", "R" ), 4.6, 0.05 ), width( a, "S", "R" ).toFixed( 3 ) );
}
{
   // a cloudy broadband sub next to a clear one on the same night: the clear one is used
   const subs = [make( "R", "n1", 0, 0, 0, 99, 1.1 ), make( "R", "n1", 0, 6, 2, 99, 1.1, 0.7 ), make( "H", "n1", 0, 5, 5, 99, 1.1 ), make( "H", "n1", 0, 9, 1, 99, 1.1, 0.8 )];
   subs[1].path = "R-cloud.xisf"; subs[3].path = "H-cloud.xisf";
   const a = analyse( subs, T );
   check( "cloudy subs ranked down", near( width( a, "H", "R" ), 3.3, 0.02 ), width( a, "H", "R" ).toFixed( 3 ) );
}
{
   // different nights and airmass
   const subs = [make( "G", "n1", 0, 0, 0, 99, 1.05 ), make( "O", "n2", 0, 5, 5, 99, 1.60 )];
   const a = analyse( subs, T );
   const e = a.estimates[0];
   check( "different nights, airmass corrected", e && !e.same && near( e.width, 4.1, 0.02 ), e ? e.width.toFixed( 3 ) : "none" );
}
{
   // combine: same-night estimates win inside a field; a doubted field counts only where nothing else does
   const f1 = { doubt: false, estimates: [{ nb: "O", width: 4.1, same: true }, { nb: "O", width: 4.6, same: false }, { nb: "H", width: 3.3, same: false }] };
   const f2 = { doubt: true, estimates: [{ nb: "O", width: 5.5, same: true }, { nb: "S", width: 4.6, same: true }, { nb: "H", width: 90, same: true }] };
   const c = E.nfw_combine( [f1, f2] );
   check( "combine", c.O.width == 4.1 && c.O.used.length == 1 && c.H.width == 3.3 && c.S.width == 4.6 && c.S.doubted && !c.O.doubted, JSON.stringify( c ) );
}
{
   check( "filter names", E.nfw_canonical( "Ha" ) == "H" && E.nfw_canonical( "'OIII'" ) == "O" && E.nfw_canonical( "s ii" ) == "S" && E.nfw_canonical( "Lum" ) == "L" && E.nfw_canonical( "Ha 3nm" ) == "" );
   check( "night from folder", E.nfw_night( "D:\\a\\NIGHT_2026-12-27\\LIGHT\\H\\x.xisf", {} ) == "2026-12-27" );
   check( "night from local time", E.nfw_night( "x.fits", { "DATE-LOC": "2026-12-28T03:10:00.123" } ) == "2026-12-27" && E.nfw_night( "x.fits", { "DATE-LOC": "2026-12-28T19:10:00" } ) == "2026-12-28" );
   check( "night from UTC and longitude", E.nfw_night( "x.fits", { "DATE-OBS": "2026-12-28T02:10:00", "SITELONG": "-99.5" } ) == "2026-12-27" );
   check( "sexagesimal", Math.abs( E.nfw_sexagesimal( "05 26 30", true ) - 81.625 ) < 1e-6 && Math.abs( E.nfw_sexagesimal( "-05 30 00", false ) + 5.5 ) < 1e-6 );
   check( "extinction", Math.abs( -2.5*Math.log10( E.nfw_extinction( 550, 1 ) ) - 0.156 ) < 0.03, ( -2.5*Math.log10( E.nfw_extinction( 550, 1 ) ) ).toFixed( 3 ) );
}
{
   // choose: nights with both kinds first, highest subs, altitude limit
   const fr = [];
   function f( filter, night, alt, i ) { fr.push( { path: filter + night + i, filter, night, alt, field: "A", pointing: null, object: "A" } ); }
   for ( let i = 0; i < 5; ++i ) { f( "H", "2026-01-01", 40 + i, i ); f( "H", "2026-01-02", 50 + i, i ); f( "H", "2026-01-03", 30 + i, i ); f( "R", "2026-01-01", 60 + i, i ); }
   const c = E.nfw_choose( fr, 2, 1, 35 );
   const hs = c.filter( x => x.filter == "H" );
   check( "choose", c.length == 4 && hs.every( x => x.night == "2026-01-01" ) && hs.map( x => x.alt ).sort().join() == "43,44", c.map( x => x.path ).join( " " ) );
}
console.log( failed ? failed + " FAILED" : "all passed" );
process.exit( failed ? 1 : 0 );
