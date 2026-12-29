// NarrowbandFilterWidth.js
//
// Measures the bandwidth of narrowband filters (H-alpha, OIII, SII) from light
// subs, for the narrowband mode of SpectrophotometricColorCalibration (SPCC).
//
// Add subs of one target taken through the narrowband filters and through at
// least one broadband filter (R, G, B or L), pick the broadband filters and
// the camera from PixInsight's filter list, press Measure. The script compares
// the same stars through both kinds of filter. The broadband curve is known,
// so the flux ratio gives the area under the narrowband curve in nm.
//
// Install: Script > Feature Scripts... > Add, choose this file's folder.
// It then appears as Script > Utilities > NarrowbandFilterWidth.
// Or run it once with Script > Execute Script File...

#feature-id    NarrowbandFilterWidth : Utilities > NarrowbandFilterWidth
#feature-info  Measures the bandwidth of narrowband filters (H-alpha, OIII, SII) \
               from light subs, by comparing the same stars through the narrowband \
               filter and through a broadband filter whose curve is known. Prints \
               the wavelength and bandwidth to enter in SPCC's narrowband mode.

#include <pjsr/ColorSpace.jsh>
#include <pjsr/DataType.jsh>
#include <pjsr/FrameStyle.jsh>
#include <pjsr/SampleType.jsh>
#include <pjsr/Sizer.jsh>
#include <pjsr/StdButton.jsh>
#include <pjsr/StdIcon.jsh>
#include <pjsr/TextAlign.jsh>
#include <pjsr/StarDetector.jsh>

#define NFW_TITLE    "NarrowbandFilterWidth"
#define NFW_VERSION  "1.0.0"
#define NFW_SETTINGS "NarrowbandFilterWidth/"

var NFW = {
   LINES: { H: 656.3, O: 500.7, S: 671.6 },          // nm
   NAMES: { H: "H-alpha", O: "OIII", S: "SII" },
   NARROW: "HOS",
   BROAD: "LRGB",
   KNOWN: { H: "H HA HALPHA H-ALPHA", O: "O OIII O3", S: "S SII S2", L: "L LUM LUMINANCE",
            R: "R RED", G: "G GREEN", B: "B BLUE" },
   QE: "Sony IMX411/455/461/533/571",
   T_DEFAULT: 5750,     // K, when the broadband filters can't give the star colour
   CLEAR: 0.97,         // a sub within 3 % of its filter's best counts as clear sky
   BLOCK: 100,          // stars per brightness block
   COMPLETE: 0.8,       // a block counts when the other sub has this much of it
   MIN_STARS: 40,
   COVER: 0.9,          // a sub must find this much of the stars its filter's best sub finds
   COLOUR_TOL: 0.05,    // mag: broadband filters that disagree by more don't fit one star colour
   MAX_STARS: 12000,    // stars measured per sub, brightest first
   GRID0: 340, GRIDSTEP: 0.25, GRIDN: 1841            // 340 to 800 nm
};

// ---------------------------------------------------------------------------
// Filter and QE curves
// ---------------------------------------------------------------------------

// "w,t,w,t,..." or [[w,t],...] -> transmission on the wavelength grid, 0 outside the curve.
function nfw_curve( data )
{
   var v = ( typeof data == "string" ) ? data.split( "," ).map( Number ) : data;
   var p = [];
   if ( v.length > 0 && typeof v[0] != "number" )
      p = v.slice();
   else
      for ( var i = 0; i + 1 < v.length; i += 2 )
         p.push( [v[i], v[i + 1]] );
   p = p.filter( function( a ) { return isFinite( a[0] ) && isFinite( a[1] ); } );
   p.sort( function( a, b ) { return a[0] - b[0]; } );
   var top = 0;
   for ( var i = 0; i < p.length; ++i )
      top = Math.max( top, p[i][1] );
   var scale = ( top > 1.5 ) ? 0.01 : 1;       // given in percent
   var g = new Float64Array( NFW.GRIDN );
   var j = 0;
   for ( var i = 0; i < NFW.GRIDN; ++i )
   {
      var w = NFW.GRID0 + i*NFW.GRIDSTEP;
      if ( p.length < 2 || w < p[0][0] || w > p[p.length - 1][0] )
         continue;
      while ( j + 2 < p.length && p[j + 1][0] < w )
         ++j;
      var a = p[j], b = p[j + 1];
      g[i] = scale*( ( b[0] > a[0] ) ? a[1] + ( b[1] - a[1] )*( w - a[0] )/( b[0] - a[0] ) : a[1] );
   }
   return g;
}

// The filter database file: the one selected in the global preferences, else the installed one.
function nfw_databasePath()
{
   var key = "Application/FiltersDatabaseFilePath";
   try
   {
      var v = Settings.readGlobal( key, DataType_String );
      if ( v != null && Settings.lastReadOK && String( v ).length > 0 && File.exists( String( v ) ) )
         return String( v );
   }
   catch ( x )
   {
   }
   return CoreApplication.libraryDirPath + "/filters.xspd";
}

// The filter set in use, the one SPCC lists, as [{ name, channel, data }]. PixInsight keeps it in
// a working copy that the FilterManager process exports. Filters added with FilterManager or
// FilterGenerator are in that copy and not in the installed file. Without FilterManager, or when
// the export fails, the database file is read.
function nfw_filterSet()
{
   if ( typeof FilterManager != "undefined" )
   {
      var path = File.systemTempDirectory + "/NarrowbandFilterWidth-filters-" + Date.now() + ".xspd";
      var set = [];
      try
      {
         var P = new FilterManager;
         P.task = ( "Task_ExportXML" in FilterManager ) ? FilterManager.Task_ExportXML
                                                                 : FilterManager.prototype.Task_ExportXML;
         P.path = path;
         P.noGUIMessages = true;
         if ( P.executeGlobal() && File.exists( path ) )
            set = nfw_readDatabase( path );
      }
      catch ( x )
      {
      }
      try
      {
         if ( File.exists( path ) )
            File.remove( path );
      }
      catch ( x )
      {
      }
      if ( set.length > 0 )
         return set;
   }
   return nfw_readDatabase( nfw_databasePath() );
}

// [{ name, channel, data }] from a filter database (.xspd).
function nfw_readDatabase( path )
{
   var text = File.readTextFile( path );
   var out = [];
   var tags = text.match( /<Filter\b[^>]*>/g ) || [];
   for ( var i = 0; i < tags.length; ++i )
   {
      var n = /\bname="([^"]*)"/.exec( tags[i] );
      var c = /\bchannel="([^"]*)"/.exec( tags[i] );
      var d = /\bdata="([^"]*)"/.exec( tags[i] );
      if ( n && d )
         out.push( { name: n[1].replace( /&amp;/g, "&" ), channel: c ? c[1] : "", data: d[1] } );
   }
   return out;
}

// { Q: pairs } or { R, G, B[, L] } from a text file: wavelength,QE or wavelength,R,G,B[,L].
function nfw_readCurveFile( path )
{
   var lines = File.readTextFile( path ).split( "\n" );
   var rows = [], count = {};
   for ( var i = 0; i < lines.length; ++i )
   {
      var p = lines[i].split( "#" )[0].trim().split( /[,;\s]+/ ).filter( function( s ) { return s.length > 0; } );
      var v = p.map( Number );
      if ( v.length < 2 || v.some( function( x ) { return !isFinite( x ); } ) )
         continue;                                     // header, comment or blank line
      rows.push( v );
      count[v.length] = ( count[v.length] || 0 ) + 1;
   }
   var n = 0;
   for ( var k in count )
      if ( n == 0 || count[k] > count[n] )
         n = parseInt( k );
   var cols = { 2: "Q", 4: "RGB", 5: "RGBL" }[n];
   rows = rows.filter( function( r ) { return r.length == n; } );
   if ( !cols || rows.length < 4 )
      throw new Error( path + ": expected lines wavelength,R,G,B or wavelength,R,G,B,L or wavelength,QE" );
   var out = {};
   for ( var c = 0; c < cols.length; ++c )
      out[cols.charAt( c )] = rows.map( function( r ) { return [r[0], r[c + 1]]; } );
   return out;
}

// ---------------------------------------------------------------------------
// Expected star signal through each broadband filter, and per nm at each line
// ---------------------------------------------------------------------------

// Whether an object has the key itself. Reading a missing key makes PixInsight print a warning.
function nfw_has( o, k )
{
   return Object.prototype.hasOwnProperty.call( o, k );
}

// The value of a key, or undefined when the object doesn't have it.
function nfw_get( o, k )
{
   return nfw_has( o, k ) ? o[k] : undefined;
}

function nfw_log10( x )
{
   return Math.log( x )/Math.LN10;
}

function nfw_extinction( w, X )
{
   var k = 0.0085*Math.pow( w/1000, -4.05 ) + 0.03*Math.pow( w/550, -1.3 ) + 0.03*Math.exp( -Math.pow( ( w - 590 )/45, 2 ) );
   return Math.pow( 10, -0.4*k*X );
}

function nfw_photons( w, teff )
{
   return Math.pow( w, -4 )/( Math.exp( 1.4388e7/( w*teff ) ) - 1 );
}

// curves: { R: grid, ... }, qe: grid
function NFWModel( curves, qe )
{
   this.t = curves;
   this.qe = qe;

   this.at = function( g, w )
   {
      var f = ( w - NFW.GRID0 )/NFW.GRIDSTEP;
      var i = Math.max( 0, Math.min( NFW.GRIDN - 2, Math.floor( f ) ) );
      return g[i] + ( g[i + 1] - g[i] )*( f - i );
   };

   this.broad = function( k, teff, X )
   {
      var t = this.t[k], s = 0, prev = 0;
      for ( var i = 0; i < NFW.GRIDN; ++i )
      {
         var w = NFW.GRID0 + i*NFW.GRIDSTEP;
         var v = ( t[i] > 0 ) ? nfw_photons( w, teff )*t[i]*this.qe[i]*nfw_extinction( w, X ) : 0;
         if ( i > 0 )
            s += 0.5*( v + prev )*NFW.GRIDSTEP;
         prev = v;
      }
      return s;
   };

   this.line = function( nb, teff, X )
   {
      var w = NFW.LINES[nb];
      return nfw_photons( w, teff )*this.at( this.qe, w )*nfw_extinction( w, X );
   };

   // Does broadband filter k pass the line of narrowband filter nb?
   this.passes = function( k, nb )
   {
      var top = 0;
      for ( var i = 0; i < NFW.GRIDN; ++i )
         top = Math.max( top, this.t[k][i] );
      return this.at( this.t[k], NFW.LINES[nb] ) >= 0.1*top;
   };

   // Extinction in mag per airmass for a filter.
   this.kExt = function( k )
   {
      if ( NFW.NARROW.indexOf( k ) >= 0 )
         return -2.5*nfw_log10( this.line( k, NFW.T_DEFAULT, 1 )/this.line( k, NFW.T_DEFAULT, 0 ) );
      return -2.5*nfw_log10( this.broad( k, NFW.T_DEFAULT, 1 )/this.broad( k, NFW.T_DEFAULT, 0 ) );
   };
}

// ---------------------------------------------------------------------------
// Headers
// ---------------------------------------------------------------------------

// One of H O S L R G B for a FILTER keyword, else "".
function nfw_canonical( name )
{
   var n = String( name || "" ).replace( /'/g, "" ).trim().toUpperCase().replace( /[_ ]/g, "" );
   for ( var k in NFW.KNOWN )
      if ( NFW.KNOWN[k].split( " " ).indexOf( n ) >= 0 )
         return k;
   return "";
}

function nfw_sexagesimal( v, hours )
{
   var s = String( v ).trim();
   var p = s.split( /[ :hdms°'"]+/ ).filter( function( x ) { return x.length > 0 && x != "+" && x != "-"; } ).map( function( x ) { return Math.abs( parseFloat( x ) ); } );
   if ( p.length == 0 || !isFinite( p[0] ) )
      return NaN;
   var val = p[0] + ( p.length > 1 ? p[1] : 0 )/60 + ( p.length > 2 ? p[2] : 0 )/3600;
   if ( s.charAt( 0 ) == "-" )
      val = -val;
   return hours ? val*15 : val;
}

// The night a sub belongs to, as YYYY-MM-DD: local noon to local noon.
function nfw_night( path, h )
{
   var m = /NIGHT_(\d{4}-\d{2}-\d{2})/.exec( path.replace( /\\/g, "/" ) );
   if ( m )
      return m[1];
   var local = nfw_get( h, "DATE-LOC" ), utc = nfw_get( h, "DATE-OBS" );
   var v = local || utc;
   if ( !v )
      return "unknown";
   var d = /(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec( v );
   if ( !d )
      return String( v ).substring( 0, 10 );
   var t = Date.UTC( +d[1], +d[2] - 1, +d[3], +d[4], +d[5] );
   if ( !local )
   {
      var lon = parseFloat( nfw_get( h, "SITELONG" ) || nfw_get( h, "LONG-OBS" ) || "" );
      if ( isFinite( lon ) )
         t += lon/15*3600000;
   }
   return ( new Date( t - 12*3600000 ) ).toISOString().substring( 0, 10 );
}

// Header facts of one file: { path, filter, filterName, exp, night, alt, X, pointing, loose, object, gain, egain, light, colour }
function nfw_readHeader( path )
{
   var F = new FileFormat( File.extractExtension( path ).toLowerCase(), true, false );
   if ( F.isNull )
      throw new Error( "no installed file format reads " + path );
   var f = new FileFormatInstance( F );
   if ( f.isNull )
      throw new Error( "can't open " + path );
   var d = f.open( path, "verbosity 0" );
   if ( !d || d.length < 1 )
      throw new Error( "can't open " + path );
   var h = {};
   var kw = F.canStoreKeywords ? f.keywords : [];
   for ( var i = 0; i < kw.length; ++i )
      if ( !( kw[i].name in h ) )
         h[kw[i].name] = kw[i].strippedValue;
   var colour = d[0].numberOfChannels > 1 || String( nfw_get( h, "BAYERPAT" ) || "" ).trim().length > 0;
   f.close();

   var typ = String( nfw_get( h, "IMAGETYP" ) || "LIGHT" ).toUpperCase();
   var num = function( k ) { var x = parseFloat( nfw_get( h, k ) ); return isFinite( x ) ? x : NaN; };
   var alt = num( "CENTALT" );
   if ( !isFinite( alt ) )
      alt = num( "OBJCTALT" );
   var X = num( "AIRMASS" );
   if ( !isFinite( alt ) && isFinite( X ) && X >= 1 )
      alt = Math.asin( 1/X )*180/Math.PI;
   if ( !( isFinite( X ) && X >= 1 ) )
      X = isFinite( alt ) && alt > 5 ? 1/Math.sin( alt*Math.PI/180 ) : NaN;

   var pointing = null, loose = false;
   var ra = nfw_sexagesimal( nfw_get( h, "OBJCTRA" ) || "", true ), dec = nfw_sexagesimal( nfw_get( h, "OBJCTDEC" ) || "", false );
   if ( isFinite( ra ) && isFinite( dec ) )
      pointing = [ra, dec];
   else if ( isFinite( num( "RA" ) ) && isFinite( num( "DEC" ) ) )
   {
      pointing = [num( "RA" ), num( "DEC" )];
      loose = true;                             // where the mount was, not the target
   }
   var exp = num( "EXPTIME" );
   if ( !( exp > 0 ) )
      exp = num( "EXPOSURE" );
   return { path: path, filterName: String( nfw_get( h, "FILTER" ) || "" ).trim(), filter: nfw_canonical( nfw_get( h, "FILTER" ) ),
            exp: exp > 0 ? exp : 0, night: nfw_night( path, h ), alt: isFinite( alt ) ? alt : null, X: isFinite( X ) ? X : null,
            pointing: pointing, loose: loose, object: String( nfw_get( h, "OBJECT" ) || "" ).trim(),
            gain: String( nfw_get( h, "GAIN" ) || "" ).trim(), egain: isFinite( num( "EGAIN" ) ) ? num( "EGAIN" ) : 0,
            light: typ.indexOf( "LIGHT" ) >= 0 && typ.indexOf( "MASTER" ) < 0, colour: colour };
}

function nfw_separation( a, b )
{
   var r = Math.PI/180;
   var c = Math.sin( a[1]*r )*Math.sin( b[1]*r ) + Math.cos( a[1]*r )*Math.cos( b[1]*r )*Math.cos( ( a[0] - b[0] )*r );
   return Math.acos( Math.max( -1, Math.min( 1, c ) ) )/r;
}

// Sets frame.field: frames of one target share a name.
function nfw_groupFields( frames )
{
   var fields = [], used = {};
   function unique( name )
   {
      var base = name || "field", n = base;
      for ( var i = 2; n in used; ++i )
         n = base + " (" + i + ")";
      used[n] = true;
      return n;
   }
   for ( var pass = 0; pass < 2; ++pass )           // target coordinates first, mount readings second
      for ( var i = 0; i < frames.length; ++i )
      {
         var f = frames[i];
         if ( !f.pointing || f.loose != ( pass == 1 ) )
            continue;
         var tol = f.loose ? 1.5 : 0.25, hit = null;
         for ( var j = 0; j < fields.length && !hit; ++j )
            if ( nfw_separation( fields[j].centre, f.pointing ) <= tol )
               hit = fields[j];
         if ( !hit )
         {
            hit = { centre: f.pointing, name: unique( f.object ) };
            fields.push( hit );
         }
         f.field = hit.name;
      }
   var byObject = {};
   for ( var i = 0; i < frames.length; ++i )
      if ( !frames[i].pointing )
      {
         var o = frames[i].object || "unknown field";
         if ( !( o in byObject ) )
            byObject[o] = ( o in used ) ? o : unique( o );
         frames[i].field = byObject[o];
      }
}

// The frames to measure: per field and filter a few nights, per night the highest subs.
function nfw_choose( frames, perNight, nights, minAlt )
{
   var high = frames.filter( function( f ) { return f.filter && ( f.alt == null || f.alt >= minAlt ); } );
   var groups = {}, on = {};
   for ( var i = 0; i < high.length; ++i )
   {
      var f = high[i], g = f.field + "\n" + f.filter + "\n" + f.night;
      ( groups[g] = groups[g] || [] ).push( f );
      var o = f.field + "\n" + f.night;
      on[o] = ( on[o] || "" ) + f.filter;
   }
   var sets = {};
   for ( var g in groups )
   {
      var p = g.split( "\n" );
      ( sets[p[0] + "\n" + p[1]] = sets[p[0] + "\n" + p[1]] || [] ).push( p[2] );
   }
   var out = [];
   Object.keys( sets ).sort().forEach( function( s )
   {
      var p = s.split( "\n" ), field = p[0], k = p[1];
      var other = ( NFW.BROAD.indexOf( k ) >= 0 ) ? NFW.NARROW : NFW.BROAD;
      function worth( night )                    // nights that also have the other kind of filter come first
      {
         var n = 0, shot = on[field + "\n" + night];
         for ( var i = 0; i < other.length; ++i )
            if ( shot.indexOf( other.charAt( i ) ) >= 0 )
               ++n;
         return n;
      }
      var mine = sets[s].slice().sort( function( a, b ) { return ( worth( b ) - worth( a ) ) || ( a < b ? 1 : a > b ? -1 : 0 ); } );
      mine.slice( 0, nights ).forEach( function( night )
      {
         var g = groups[field + "\n" + k + "\n" + night].slice().sort( function( a, b ) { return ( b.alt || 0 ) - ( a.alt || 0 ); } );
         out = out.concat( g.slice( 0, perNight ) );
      } );
   } );
   return out;
}

// ---------------------------------------------------------------------------
// One sub: stars and their fluxes
// ---------------------------------------------------------------------------

// A grid over points for neighbour searches.
function NFWIndex( x, y, n, cell )
{
   this.x = x; this.y = y; this.cell = cell;
   var minx = Infinity, miny = Infinity, maxx = -Infinity, maxy = -Infinity;
   for ( var i = 0; i < n; ++i )
   {
      minx = Math.min( minx, x[i] ); maxx = Math.max( maxx, x[i] );
      miny = Math.min( miny, y[i] ); maxy = Math.max( maxy, y[i] );
   }
   if ( n == 0 )
      minx = miny = maxx = maxy = 0;
   this.x0 = minx; this.y0 = miny;
   this.nx = Math.floor( ( maxx - minx )/cell ) + 1;
   this.ny = Math.floor( ( maxy - miny )/cell ) + 1;
   this.start = new Int32Array( this.nx*this.ny + 1 );
   this.items = new Int32Array( n );
   var c = new Int32Array( n );
   for ( var i = 0; i < n; ++i )
   {
      c[i] = Math.floor( ( y[i] - miny )/cell )*this.nx + Math.floor( ( x[i] - minx )/cell );
      ++this.start[c[i] + 1];
   }
   for ( var i = 0; i < this.nx*this.ny; ++i )
      this.start[i + 1] += this.start[i];
   var fill = new Int32Array( this.nx*this.ny );
   for ( var i = 0; i < n; ++i )
      this.items[this.start[c[i]] + fill[c[i]]++] = i;

   // Calls fn( index, distance squared ) for every point within r of ( px, py ).
   this.near = function( px, py, r, fn )
   {
      var cx0 = Math.max( 0, Math.floor( ( px - r - this.x0 )/this.cell ) ), cx1 = Math.min( this.nx - 1, Math.floor( ( px + r - this.x0 )/this.cell ) );
      var cy0 = Math.max( 0, Math.floor( ( py - r - this.y0 )/this.cell ) ), cy1 = Math.min( this.ny - 1, Math.floor( ( py + r - this.y0 )/this.cell ) );
      var r2 = r*r;
      for ( var cy = cy0; cy <= cy1; ++cy )
         for ( var cx = cx0; cx <= cx1; ++cx )
         {
            var c = cy*this.nx + cx;
            for ( var k = this.start[c]; k < this.start[c + 1]; ++k )
            {
               var i = this.items[k], dx = this.x[i] - px, dy = this.y[i] - py, d2 = dx*dx + dy*dy;
               if ( d2 <= r2 )
                  fn( i, d2 );
            }
         }
   };

   // Index of the nearest point within r, or -1. With most, only points of index below it count.
   this.nearest = function( px, py, r, most )
   {
      var best = -1, bd = Infinity;
      this.near( px, py, r, function( i, d2 ) { if ( d2 < bd && ( most == null || i < most ) ) { bd = d2; best = i; } } );
      return best;
   };

   this.count = function( px, py, r )
   {
      var n = 0;
      this.near( px, py, r, function() { ++n; } );
      return n;
   };
}

function nfw_median( a )
{
   var v = Array.prototype.slice.call( a ).sort( function( p, q ) { return p - q; } );
   var n = v.length;
   return n == 0 ? NaN : ( n & 1 ) ? v[( n - 1 ) >> 1] : 0.5*( v[n/2 - 1] + v[n/2] );
}

// Stars of one sub: { width, height, n, x, y, flux (aperture sum), sat (bool), fwhm, aperture }, brightest first.
function nfw_measureSub( path )
{
   var F = new FileFormat( File.extractExtension( path ).toLowerCase(), true, false );
   var f = new FileFormatInstance( F );
   var d = f.open( path, "verbosity 0" );
   if ( !d || d.length < 1 )
      throw new Error( "can't open " + path );
   var image = new Image( 1, 1, 1, ColorSpace_Gray, 32, SampleType_Real );
   if ( !f.readImage( image ) )
   {
      f.close();
      throw new Error( "can't read " + path );
   }
   f.close();
   var W = image.width, H = image.height;

   var sd = new StarDetector;
   sd.progressCallback = function( count, total )
   {
      if ( ( count & 255 ) == 0 )
      {
         processEvents();
         if ( console.abortRequested )
            return false;
      }
      return true;
   };
   var found = sd.stars( image );
   if ( found == null )
   {
      image.free();
      throw new Error( "stopped" );
   }
   var px = new Float32Array( W*H );
   image.getSamples( px, new Rect( 0, 0, W, H ), 0 );
   var top = image.maximum();
   image.free();

   var n = Math.min( found.length, NFW.MAX_STARS );
   var out = { width: W, height: H, n: 0, x: new Float64Array( n ), y: new Float64Array( n ), flux: new Float64Array( n ),
               sat: [], fwhm: 3, aperture: 6 };

   // FWHM from second moments of stars of middle brightness
   var widths = [];
   for ( var s = Math.floor( n/10 ); s < Math.floor( n/2 ) && widths.length < 300; ++s )
   {
      var cx = Math.round( found[s].pos.x ), cy = Math.round( found[s].pos.y ), R = 7;
      if ( cx - R < 0 || cy - R < 0 || cx + R >= W || cy + R >= H )
         continue;
      var edge = [];
      for ( var k = -R; k <= R; ++k )
         edge.push( px[( cy - R )*W + cx + k], px[( cy + R )*W + cx + k], px[( cy + k )*W + cx - R], px[( cy + k )*W + cx + R] );
      var bg = nfw_median( edge ), sum = 0, sxx = 0, peak = 0;
      for ( var dy = -5; dy <= 5; ++dy )
         for ( var dx = -5; dx <= 5; ++dx )
         {
            var v = px[( cy + dy )*W + cx + dx] - bg;
            if ( dx*dx + dy*dy > 25 )
               continue;
            peak = Math.max( peak, v + bg );
            if ( v > 0 )
            {
               sum += v;
               sxx += v*( Math.pow( found[s].pos.x - 0.5 - ( cx + dx ), 2 ) + Math.pow( found[s].pos.y - 0.5 - ( cy + dy ), 2 ) );
            }
         }
      if ( sum > 0 && peak < 0.5*top )
         widths.push( 2.3548*Math.sqrt( 0.5*sxx/sum ) );
   }
   if ( widths.length >= 10 )
      out.fwhm = Math.max( 1.5, Math.min( 12, nfw_median( widths ) ) );
   var rap = Math.max( 4, 2*out.fwhm );
   out.aperture = rap;

   // aperture sums with the median of an annulus as the background
   var R = Math.ceil( rap + 12 ) + 1, ring = [];
   for ( var s = 0; s < n; ++s )
   {
      var sx = found[s].pos.x - 0.5, sy = found[s].pos.y - 0.5;      // pixel centres at integers
      var cx = Math.round( sx ), cy = Math.round( sy );
      if ( cx - R < 0 || cy - R < 0 || cx + R >= W || cy + R >= H )
         continue;
      ring.length = 0;
      var sum = 0, np = 0, peak = 0;
      for ( var dy = -R; dy <= R; ++dy )
         for ( var dx = -R; dx <= R; ++dx )
         {
            var rr = Math.sqrt( Math.pow( cx + dx - sx, 2 ) + Math.pow( cy + dy - sy, 2 ) );
            var v = px[( cy + dy )*W + cx + dx];
            if ( rr <= rap )
            {
               sum += v; ++np;
               if ( v > peak )
                  peak = v;
            }
            else if ( rr > rap + 4 && rr < rap + 12 )
               ring.push( v );
         }
      var flux = sum - np*nfw_median( ring );
      if ( !( flux > 0 ) )
         continue;
      out.x[out.n] = sx; out.y[out.n] = sy; out.flux[out.n] = flux;
      out.sat.push( peak >= 0.7*top );
      ++out.n;
   }
   return out;
}

// ---------------------------------------------------------------------------
// Matching the stars of one sub to the stars of another
// ---------------------------------------------------------------------------

// Least-squares affine map ( x, y ) -> ( X, Y ) from point pairs. Returns [a, b, c, d, e, f]: X = a x + b y + c, Y = d x + e y + f.
function nfw_affine( x, y, X, Y, n )
{
   var sxx = 0, sxy = 0, sx = 0, syy = 0, sy = 0, bX = [0, 0, 0], bY = [0, 0, 0];
   for ( var i = 0; i < n; ++i )
   {
      sxx += x[i]*x[i]; sxy += x[i]*y[i]; sx += x[i]; syy += y[i]*y[i]; sy += y[i];
      bX[0] += x[i]*X[i]; bX[1] += y[i]*X[i]; bX[2] += X[i];
      bY[0] += x[i]*Y[i]; bY[1] += y[i]*Y[i]; bY[2] += Y[i];
   }
   var m = [[sxx, sxy, sx], [sxy, syy, sy], [sx, sy, n]];
   var det = m[0][0]*( m[1][1]*m[2][2] - m[1][2]*m[2][1] ) - m[0][1]*( m[1][0]*m[2][2] - m[1][2]*m[2][0] ) + m[0][2]*( m[1][0]*m[2][1] - m[1][1]*m[2][0] );
   if ( !( Math.abs( det ) > 1e-9 ) )
      return null;
   function solve( b )
   {
      var r = [];
      for ( var c = 0; c < 3; ++c )
      {
         var q = [m[0].slice(), m[1].slice(), m[2].slice()];
         for ( var k = 0; k < 3; ++k )
            q[k][c] = b[k];
         r.push( ( q[0][0]*( q[1][1]*q[2][2] - q[1][2]*q[2][1] ) - q[0][1]*( q[1][0]*q[2][2] - q[1][2]*q[2][0] ) + q[0][2]*( q[1][0]*q[2][1] - q[1][1]*q[2][0] ) )/det );
      }
      return r;
   }
   return solve( bX ).concat( solve( bY ) );
}

function nfw_invert( t )
{
   var det = t[0]*t[4] - t[1]*t[3];
   var a = t[4]/det, b = -t[1]/det, d = -t[3]/det, e = t[0]/det;
   return [a, b, -( a*t[2] + b*t[5] ), d, e, -( d*t[2] + e*t[5] )];
}

// The affine map from sub s to sub r, both as star lists sorted by flux, or null.
// Pairs of bright stars with the same separation vote for a rotation, then for a shift.
function nfw_register( s, r )
{
   function bright( a, most )
   {
      var idx = [];
      for ( var i = 0; i < a.n && idx.length < most; ++i )
         idx.push( i );
      return idx;
   }
   var S = bright( s, 200 ), Rr = bright( r, 200 );
   if ( S.length < 12 || Rr.length < 12 )
      return { fail: "too few stars" };

   // pairs of r in both directions, sorted by length
   var pr = [];
   for ( var i = 0; i < Rr.length; ++i )
      for ( var j = 0; j < Rr.length; ++j )
         if ( i != j )
         {
            var dx = r.x[Rr[j]] - r.x[Rr[i]], dy = r.y[Rr[j]] - r.y[Rr[i]], dd = Math.sqrt( dx*dx + dy*dy );
            if ( dd >= 150 )
               pr.push( [dd, Math.atan2( dy, dx ), i] );
         }
   pr.sort( function( a, b ) { return a[0] - b[0]; } );
   var BINS = 1440, hist = new Int32Array( BINS ), TWO = 2*Math.PI;
   var cap = 600000, cs = new Int32Array( cap ), cr = new Int32Array( cap ), ca = new Float32Array( cap ), nc = 0;
   for ( var i = 0; i < S.length; ++i )
      for ( var j = i + 1; j < S.length; ++j )
      {
         var dx = s.x[S[j]] - s.x[S[i]], dy = s.y[S[j]] - s.y[S[i]], dd = Math.sqrt( dx*dx + dy*dy );
         if ( dd < 150 )
            continue;
         var th = Math.atan2( dy, dx ), lo = 0, hi = pr.length;
         while ( lo < hi )
         {
            var mid = ( lo + hi ) >> 1;
            if ( pr[mid][0] < dd - 1.5 ) lo = mid + 1; else hi = mid;
         }
         for ( var k = lo; k < pr.length && pr[k][0] <= dd + 1.5 && nc < cap; ++k )
         {
            var a = pr[k][1] - th;
            a -= TWO*Math.floor( a/TWO );
            ++hist[Math.min( BINS - 1, Math.floor( a/TWO*BINS ) )];
            cs[nc] = i; cr[nc] = pr[k][2]; ca[nc] = a; ++nc;
         }
      }
   // A pair of stars fits a rotation and the same rotation plus 180 degrees equally well,
   // so the peak is looked for in the histogram folded at 180 degrees and both rotations are tried.
   var HALF = BINS/2, best = 0, bestv = -1;
   for ( var b = 0; b < HALF; ++b )
   {
      var v = 0;
      for ( var o = -1; o <= 1; ++o )
         v += hist[( b + o + BINS ) % BINS] + hist[( b + o + HALF + BINS ) % BINS];
      if ( v > bestv ) { bestv = v; best = b; }
   }

   // The shift most pairs agree on, for the rotation near centre: { n, t }.
   function shift( centre )
   {
      var inPeak = [], da = [];
      for ( var c = 0; c < nc; ++c )
      {
         var d = ca[c] - centre;
         d -= TWO*Math.round( d/TWO );
         if ( Math.abs( d ) <= 1.5*TWO/BINS )
         {
            inPeak.push( c );
            da.push( d );
         }
      }
      if ( inPeak.length < 20 )
         return { n: 0, t: null };
      var rot = centre + nfw_median( da );
      var co = Math.cos( rot ), si = Math.sin( rot );
      var votes = {}, CELL = 8, bestKey = null, bestN = 0;
      for ( var q = 0; q < inPeak.length; ++q )
      {
         var c = inPeak[q], a = S[cs[c]], b = Rr[cr[c]];
         var tx = r.x[b] - ( co*s.x[a] - si*s.y[a] ), ty = r.y[b] - ( si*s.x[a] + co*s.y[a] );
         var key = Math.round( tx/CELL ) + "," + Math.round( ty/CELL );
         votes[key] = ( votes[key] || 0 ) + 1;
      }
      for ( var key in votes )
      {
         var p = key.split( "," ), sum = 0;
         for ( var ax = -1; ax <= 1; ++ax )
            for ( var ay = -1; ay <= 1; ++ay )
               sum += votes[( +p[0] + ax ) + "," + ( +p[1] + ay )] || 0;
         if ( sum > bestN ) { bestN = sum; bestKey = p; }
      }
      return { n: bestN, t: [co, -si, +bestKey[0]*CELL, si, co, +bestKey[1]*CELL] };
   }
   var one = shift( ( best + 0.5 )/BINS*TWO ), two = shift( ( best + HALF + 0.5 )/BINS*TWO );
   var start = ( two.n > one.n ) ? two : one;
   if ( !start.t )
      return { fail: "no rotation found in " + nc + " pairs" };
   var t = start.t;

   // refine on more and more stars
   var index = new NFWIndex( r.x, r.y, r.n, 32 );
   var steps = [[400, 1500, 12], [2000, 6000, 5], [s.n, r.n, 3], [s.n, r.n, 3]], count = 0, rms = 0;
   for ( var step = 0; step < steps.length; ++step )
   {
      var most = Math.min( s.n, steps[step][0] ), tol = steps[step][2];
      var ax = [], ay = [], bx = [], by = [], res = 0;
      for ( var i = 0; i < most; ++i )
      {
         var X = t[0]*s.x[i] + t[1]*s.y[i] + t[2], Y = t[3]*s.x[i] + t[4]*s.y[i] + t[5];
         var j = index.nearest( X, Y, tol, steps[step][1] );
         if ( j >= 0 )
         {
            ax.push( s.x[i] ); ay.push( s.y[i] ); bx.push( r.x[j] ); by.push( r.y[j] );
            res += Math.pow( r.x[j] - X, 2 ) + Math.pow( r.y[j] - Y, 2 );
         }
      }
      count = ax.length;
      rms = count ? Math.sqrt( res/count ) : 0;
      if ( count < 12 )
         return { fail: format( "step %d: %d stars, shift %.0f %.0f, %d votes", step, count, t[2], t[5], start.n ) };
      var next = nfw_affine( ax, ay, bx, by, count );
      if ( !next )
         return { fail: "no fit" };
      t = next;
   }
   if ( count < Math.max( 30, 0.15*Math.min( s.n, r.n ) ) || rms > 1.5 )
      return { fail: format( "%d stars of %d and %d matched, rms %.2f px", count, s.n, r.n, rms ) };
   return { map: t, inverse: nfw_invert( t ), stars: count, rms: rms };
}

// Gives sub s its keys: for each of its stars, the star of the reference list it is.
// s.rate[key] is the star's signal per second, NaN where the sub has no clean measurement.
function nfw_assignKeys( s, ref, refIndex, scale )
{
   var t = s.map, tol = Math.max( 2, s.fwhm ), claimed = new Int32Array( ref.n ), who = new Int32Array( ref.n );
   s.rate = new Float64Array( ref.n );
   for ( var k = 0; k < ref.n; ++k )
      s.rate[k] = NaN;
   for ( var i = 0; i < s.n; ++i )
   {
      var X = t[0]*s.x[i] + t[1]*s.y[i] + t[2], Y = t[3]*s.x[i] + t[4]*s.y[i] + t[5];
      var k = refIndex.nearest( X, Y, tol );
      if ( k < 0 )
         continue;
      ++claimed[k];
      who[k] = i;
   }
   s.keys = [];
   for ( var k = 0; k < ref.n; ++k )
   {
      if ( claimed[k] != 1 || s.sat[who[k]] || ref.sat[k] )
         continue;                              // not found, a close pair, or saturated
      if ( refIndex.count( ref.x[k], ref.y[k], Math.max( s.aperture, ref.aperture ) + 2 ) > 1 )
         continue;                              // a second star inside the aperture
      s.rate[k] = s.flux[who[k]]*scale;
      s.keys.push( k );
   }
}

// ---------------------------------------------------------------------------
// Comparing subs
// ---------------------------------------------------------------------------

// Is reference star k inside sub s's frame?
function nfw_inFrame( s, ref, k )
{
   var t = s.inverse, m = 40;
   var x = t[0]*ref.x[k] + t[1]*ref.y[k] + t[2], y = t[3]*ref.x[k] + t[4]*ref.y[k] + t[5];
   return x > m && x < s.width - m && y > m && y < s.height - m;
}

// Stars of a, brightest first, down to where b stops finding them: the keys measured in both.
// The longest run of blocks in which b has at least COMPLETE of the stars is kept: it leaves out
// the bright end where b saturates and the faint end where b only finds the stars that happen
// to be bright in its filter.
function nfw_completePart( a, b, ref )
{
   var keys = a.keys.filter( function( k ) { return nfw_inFrame( b, ref, k ); } );
   keys.sort( function( p, q ) { return a.rate[q] - a.rate[p]; } );
   var found = keys.map( function( k ) { return !isNaN( b.rate[k] ); } );
   var nb = Math.floor( keys.length/NFW.BLOCK );
   if ( nb == 0 )
   {
      var have = found.filter( function( v ) { return v; } ).length;
      return ( keys.length > 0 && have/keys.length >= NFW.COMPLETE ) ? keys.filter( function( k, i ) { return found[i]; } ) : [];
   }
   var best = [0, 0], start = 0, run = 0;
   for ( var i = 0; i <= nb; ++i )
   {
      var ok = false;
      if ( i < nb )
      {
         var have = 0;
         for ( var j = i*NFW.BLOCK; j < ( i + 1 )*NFW.BLOCK; ++j )
            if ( found[j] )
               ++have;
         ok = have/NFW.BLOCK >= NFW.COMPLETE;
      }
      if ( ok )
         ++run;
      else
      {
         if ( run > best[1] - best[0] )
            best = [start, start + run];
         start = i + 1;
         run = 0;
      }
   }
   var out = [];
   for ( var j = best[0]*NFW.BLOCK; j < best[1]*NFW.BLOCK; ++j )
      if ( found[j] )
         out.push( keys[j] );
   return out;
}

// Fraction of ref sub's stars of middle brightness that s also has.
function nfw_coverage( s, best, ref )
{
   var keys = best.keys.filter( function( k ) { return nfw_inFrame( s, ref, k ); } );
   keys.sort( function( p, q ) { return best.rate[q] - best.rate[p]; } );
   var mid = keys.slice( Math.floor( keys.length/10 ), Math.max( Math.floor( keys.length/10 ) + 1, Math.floor( 6*keys.length/10 ) ) );
   if ( mid.length < NFW.MIN_STARS )
      return 0;
   return mid.filter( function( k ) { return !isNaN( s.rate[k] ); } ).length/mid.length;
}

// { ratio: median of rate a / rate b over the same stars, error: as a fraction, stars } or null.
function nfw_starRatio( a, b, ref )
{
   var inB = {}, pb = nfw_completePart( b, a, ref );
   for ( var i = 0; i < pb.length; ++i )
      inB[pb[i]] = true;
   var use = nfw_completePart( a, b, ref ).filter( function( k ) { return nfw_has( inB, k ); } );
   if ( use.length < NFW.MIN_STARS )
      return null;
   var lr = use.map( function( k ) { return Math.log( a.rate[k]/b.rate[k] ); } );
   var med = nfw_median( lr );
   var mad = 1.4826*nfw_median( lr.map( function( v ) { return Math.abs( v - med ); } ) );
   return { ratio: Math.exp( med ), error: 1.2533*mad/Math.sqrt( use.length ), stars: use.length };
}

// Gives every sub of one filter .clear: its throughput relative to the best, corrected to the zenith.
// Returns { kept, lost }.
function nfw_rankSubs( subs, kExt, ref )
{
   var best = subs[0];
   for ( var i = 1; i < subs.length; ++i )
      if ( subs[i].keys.length > best.keys.length )
         best = subs[i];
   var top = 0;
   subs.forEach( function( s )
   {
      var r = ( s === best ) ? { ratio: 1 } : ( nfw_coverage( s, best, ref ) >= NFW.COVER ) ? nfw_starRatio( s, best, ref ) : null;
      s.clear = r ? r.ratio*Math.pow( 10, 0.4*kExt*( s.X - best.X ) ) : 0;
      top = Math.max( top, s.clear );
   } );
   subs.forEach( function( s ) { s.clear = top > 0 ? s.clear/top : 0; } );
   return { kept: subs.filter( function( s ) { return s.clear > 0; } ), lost: subs.filter( function( s ) { return !( s.clear > 0 ); } ) };
}

// Pairs of subs to compare for two filters: the same night where both were clear, else best against best.
function nfw_subPairs( sa, sb )
{
   function clearest( list, night )
   {
      var best = null;
      list.forEach( function( s ) { if ( ( night == null || s.night == night ) && ( !best || s.clear > best.clear ) ) best = s; } );
      return best;
   }
   var out = [], nights = {};
   sa.forEach( function( s ) { nights[s.night] = 1; } );
   Object.keys( nights ).sort().forEach( function( night )
   {
      var a = clearest( sa, night ), b = clearest( sb, night );
      if ( a && b && a.clear >= NFW.CLEAR && b.clear >= NFW.CLEAR )
         out.push( [a, b, true] );
   } );
   if ( out.length == 0 && sa.length > 0 && sb.length > 0 )
      out.push( [clearest( sa, null ), clearest( sb, null ), false] );
   return out;
}

function nfw_minimize( fn, lo, hi )
{
   var g = ( Math.sqrt( 5 ) - 1 )/2, a = lo, b = hi;
   var c = b - g*( b - a ), d = a + g*( b - a ), fc = fn( c ), fd = fn( d );
   for ( var i = 0; i < 60; ++i )
      if ( fc < fd )
      {
         b = d; d = c; fd = fc; c = b - g*( b - a ); fc = fn( c );
      }
      else
      {
         a = c; c = d; fc = fd; d = a + g*( b - a ); fd = fn( d );
      }
   return 0.5*( a + b );
}

// Bandwidth estimates for one field. subs have filter, night, X, keys, rate, clear is set here.
// Returns { estimates: [{ nb, ref, width, ratio, stars, same, pairs }], teff, fitted, rms, checked }.
function nfw_analyse( subs, model, ref, teffGiven, say )
{
   var by = {};
   subs.forEach( function( s ) { ( by[s.filter] = by[s.filter] || [] ).push( s ); } );
   for ( var k in by )
   {
      if ( NFW.BROAD.indexOf( k ) >= 0 && !model.t[k] )
      {
         delete by[k];
         continue;
      }
      var r = nfw_rankSubs( by[k], model.kExt( k ), ref );
      by[k] = r.kept;
      r.lost.forEach( function( s ) { say( "    " + k + " " + s.night + " left out, it misses stars the other " + k + " subs have (cloud or trailing)  " + File.extractName( s.path ) ); } );
      r.kept.forEach( function( s ) { say( format( "    %s %s airmass %.2f stars %5d clear %.3f  %s", k, s.night, s.X, s.keys.length, s.clear, File.extractName( s.path ) ) ); } );
   }

   function observed( a, b )
   {
      var out = [];
      nfw_subPairs( by[a] || [], by[b] || [] ).forEach( function( p )
      {
         var r = nfw_starRatio( p[0], p[1], ref );
         if ( r )
         {
            out.push( { ratio: r.ratio, Xa: p[0].X, Xb: p[1].X, stars: r.stars, same: p[2] } );
            say( format( "    %s/%s %s vs %s: ratio %.5g +-%.1f%% on %d stars", a, b, p[0].night, p[1].night, r.ratio, 100*r.error, r.stars ) );
         }
      } );
      return out;
   }
   function middle( obs, pick )
   {
      return nfw_median( obs.map( pick ) );
   }

   // star colour from the broadband filters
   var broad = "BGRL".split( "" ).filter( function( k ) { return by[k] && by[k].length > 0; } );
   var colours = [];
   for ( var i = 0; i < broad.length; ++i )
      for ( var j = i + 1; j < broad.length; ++j )
      {
         var obs = observed( broad[i], broad[j] );
         if ( obs.length > 0 )
         {
            obs.sort( function( p, q ) { return p.ratio - q.ratio; } );
            var o = obs[Math.floor( obs.length/2 )];
            colours.push( { a: broad[i], b: broad[j], ratio: o.ratio, Xa: o.Xa, Xb: o.Xb } );
         }
      }
   function misfit( t )
   {
      var s = 0;
      colours.forEach( function( c ) { s += Math.pow( 2.5*nfw_log10( c.ratio/( model.broad( c.a, t, c.Xa )/model.broad( c.b, t, c.Xb ) ) ), 2 ); } );
      return s;
   }
   var fitted = !teffGiven && colours.length >= 1;
   var teff = fitted ? nfw_minimize( misfit, 3000, 15000 ) : ( teffGiven || NFW.T_DEFAULT );
   var rms = colours.length ? Math.sqrt( misfit( teff )/colours.length ) : null;

   var out = [];
   NFW.NARROW.split( "" ).forEach( function( nb )
   {
      if ( !by[nb] || by[nb].length == 0 )
         return;
      NFW.BROAD.split( "" ).forEach( function( k )
      {
         if ( !by[k] || by[k].length == 0 || !model.passes( k, nb ) )
            return;
         var obs = observed( nb, k );
         if ( obs.length == 0 )
            return;
         out.push( { nb: nb, ref: k,
                     width: middle( obs, function( o ) { return o.ratio*model.broad( k, teff, o.Xb )/model.line( nb, teff, o.Xa ); } ),
                     ratio: middle( obs, function( o ) { return o.ratio; } ),
                     stars: Math.round( middle( obs, function( o ) { return o.stars; } ) ), same: obs[0].same, pairs: obs.length } );
      } );
   } );
   return { estimates: out, teff: teff, fitted: fitted, rms: rms, checked: fitted && broad.length > 2 };
}

// Final width per narrowband filter from every field's estimates: { nb: { width, used: [widths], doubted } }.
// Within a field, estimates from one night are used alone when there are any. A field in doubt
// counts only for a filter that no other field measured.
function nfw_combine( fields )
{
   var got = {};
   fields.forEach( function( f )
   {
      NFW.NARROW.split( "" ).forEach( function( nb )
      {
         var mine = f.estimates.filter( function( e ) { return e.nb == nb && e.width >= 0.5 && e.width <= 40; } );
         var same = mine.filter( function( e ) { return e.same; } );
         var use = same.length ? same : mine;
         f.estimates.forEach( function( e ) { if ( e.nb == nb ) e.use = use.indexOf( e ) >= 0; } );
         use.forEach( function( e ) { ( got[nb] = got[nb] || [] ).push( { width: e.width, doubt: f.doubt } ); } );
      } );
   } );
   var out = {};
   for ( var nb in got )
   {
      var sure = got[nb].filter( function( w ) { return !w.doubt; } );
      var use = ( sure.length ? sure : got[nb] ).map( function( w ) { return w.width; } );
      out[nb] = { width: nfw_median( use ), used: use, doubted: sure.length == 0 };
   }
   return out;
}

// ---------------------------------------------------------------------------
// The run
// ---------------------------------------------------------------------------

// job: { frames (with field, filter), curves: { R, G, B, L as grids }, curveNames, qe: grid, qeName,
//        perNight, nights, minAlt, temperature (0 = fit) }
// Returns { text, final, ok }.
function nfw_run( job, say )
{
   var lines = [];
   function out( s )
   {
      lines.push( s );
      say( s );
   }
   var model = new NFWModel( job.curves, job.qe );
   var chosen = nfw_choose( job.frames, job.perNight, job.nights, job.minAlt );
   var names = "RGBL".split( "" ).filter( function( k ) { return nfw_has( job.curves, k ); } ).map( function( k ) { return k + " " + job.curveNames[k]; } );
   out( "filters: " + names.join( ", " ) + "; QE " + job.qeName );
   out( chosen.length + " of " + job.frames.length + " subs to measure" );

   var fieldNames = [];
   chosen.forEach( function( f ) { if ( fieldNames.indexOf( f.field ) < 0 ) fieldNames.push( f.field ); } );
   var results = [], measured = 0;
   var allGain = chosen.every( function( f ) { return f.egain > 0; } );

   for ( var fi = 0; fi < fieldNames.length; ++fi )
   {
      var mine = chosen.filter( function( f ) { return f.field == fieldNames[fi]; } );
      var have = {};
      mine.forEach( function( f ) { have[f.filter] = true; } );
      var narrow = NFW.NARROW.split( "" ).filter( function( k ) { return nfw_has( have, k ); } );
      var broad = NFW.BROAD.split( "" ).filter( function( k ) { return nfw_has( have, k ) && nfw_has( job.curves, k ); } );
      out( "" );
      out( "field " + fieldNames[fi] );
      if ( narrow.length == 0 || broad.length == 0 )
      {
         out( "  only " + Object.keys( have ).sort().join( ", " ) + " here: a narrowband and a broadband filter with a curve are both needed" );
         continue;
      }
      var gains = {};
      mine.forEach( function( f ) { gains[f.gain] = true; } );
      if ( !allGain && Object.keys( gains ).length > 1 )
      {
         out( "  the subs have different GAIN values (" + Object.keys( gains ).join( ", " ) + ") and no EGAIN keyword: they can't be compared" );
         continue;
      }

      // stars of every sub
      var subs = [];
      for ( var i = 0; i < mine.length; ++i )
      {
         var f = mine[i];
         processEvents();
         if ( console.abortRequested )
            throw new Error( "stopped" );
         ++measured;
         say( format( "  [%d/%d] %s", measured, chosen.length, File.extractName( f.path ) ) );
         var m;
         try
         {
            m = nfw_measureSub( f.path );
         }
         catch ( x )
         {
            if ( x.message == "stopped" )
               throw x;
            out( "    " + f.filter + " " + f.night + " left out, " + x.message + "  " + File.extractName( f.path ) );
            continue;
         }
         if ( m.n < NFW.MIN_STARS || !( f.exp > 0 ) )
         {
            out( "    " + f.filter + " " + f.night + " left out, " + ( f.exp > 0 ? "only " + m.n + " stars" : "no exposure time in the header" ) + "  " + File.extractName( f.path ) );
            continue;
         }
         m.path = f.path; m.filter = f.filter; m.night = f.night; m.exp = f.exp;
         m.X = ( f.X != null ) ? f.X : 1.2;
         m.scale = ( allGain ? f.egain : 1 )/f.exp;
         subs.push( m );
      }
      if ( subs.length < 2 )
      {
         out( "  fewer than two subs could be measured" );
         continue;
      }

      // one star list for the field: the sub with the most stars
      var ref = subs[0];
      subs.forEach( function( s ) { if ( s.n > ref.n ) ref = s; } );
      var refIndex = new NFWIndex( ref.x, ref.y, ref.n, 32 );
      var usable = [];
      subs.forEach( function( s )
      {
         if ( s === ref )
         {
            s.map = [1, 0, 0, 0, 1, 0];
            s.inverse = [1, 0, 0, 0, 1, 0];
         }
         else
         {
            var t = nfw_register( s, ref );
            if ( t.fail )
            {
               say( "    registration: " + t.fail );
               out( "    " + s.filter + " " + s.night + " left out, its stars don't match the other subs of this field  " + File.extractName( s.path ) );
               return;
            }
            s.map = t.map;
            s.inverse = t.inverse;
         }
         nfw_assignKeys( s, ref, refIndex, s.scale );
         usable.push( s );
      } );
      if ( mine.some( function( f ) { return f.X == null; } ) )
         out( "  no AIRMASS or altitude keyword in some subs: airmass 1.2 assumed" );

      var a = nfw_analyse( usable, model, ref, job.temperature, say );
      a.name = fieldNames[fi];
      a.doubt = !!( a.checked && a.rms > NFW.COLOUR_TOL );
      if ( a.fitted )
         out( format( "  star colour: %.0f K blackbody, from the broadband filters", a.teff ) + ( a.checked ? format( " (they agree to %.2f mag)", a.rms ) : "" ) );
      else
         out( format( "  star colour: %.0f K blackbody, ", a.teff ) + ( job.temperature ? "as given" : "assumed: one broadband filter can't give it" ) );
      if ( a.doubt )
      {
         out( "  the broadband filters disagree by more than " + NFW.COLOUR_TOL + " mag: a broadband sub was taken through cloud," );
         out( "  or the filter or camera curves are not the ones used. This field counts only where no other field has an answer." );
      }
      if ( a.estimates.length == 0 )
      {
         out( "  no narrowband filter could be compared: no broadband filter here passes its line, or too few stars in common" );
         continue;
      }
      results.push( a );
      nfw_combine( results );
      out( "  filter   against  nights       stars   flux ratio   width" );
      a.estimates.forEach( function( e )
      {
         var odd = !( e.width >= 0.5 && e.width <= 40 );
         var note = e.use ? "" : "   not used: " + ( odd ? "not a narrowband width" : "a same-night estimate exists" );
         var when = e.same ? "same (" + e.pairs + ")" : "different";
         out( format( "  %-8s %-7s  %-11s %6d   1/%-8.1f   %.2f nm", NFW.NAMES[e.nb], e.ref, when, e.stars, 1/e.ratio, e.width ) + note );
         if ( odd )
            out( format( "    %.2f nm is not a narrowband filter: check the filter and camera curves and the FILTER keywords", e.width ) );
      } );
   }

   var final = nfw_combine( results );
   var ok = Object.keys( final ).length > 0;
   out( "" );
   if ( !ok )
      out( "No bandwidth could be measured." );
   else
   {
      out( "Bandwidths for SPCC (narrowband filters working mode):" );
      NFW.NARROW.split( "" ).forEach( function( nb )
      {
         if ( !final[nb] )
            return;
         var w = final[nb].used;
         var spread = ( w.length > 1 ) ? format( "   (%.1f to %.1f nm in %d estimates)", Math.min.apply( null, w ), Math.max.apply( null, w ), w.length ) : "   (one estimate)";
         out( format( "  %-8s wavelength %.1f nm   bandwidth %.1f nm", NFW.NAMES[nb], NFW.LINES[nb], final[nb].width ) + spread + ( final[nb].doubted ? "   in doubt, see above" : "" ) );
      } );
   }
   // for the result dialog: the answer first, the tables after it
   var cut = lines.lastIndexOf( "" );
   var summary = lines.slice( cut + 1 ).concat( [""], lines.slice( 0, cut ) ).join( "\n" );
   return { text: lines.join( "\n" ), summary: summary, final: final, ok: ok, fields: results };
}

// ---------------------------------------------------------------------------
// Dialog
// ---------------------------------------------------------------------------

// Does database entry f belong in the list for R, G, B, L or Q? The L list also has the panchromatic curves.
function nfw_inList( f, k )
{
   return f.channel == k || ( k == "L" && f.channel == "PAN" );
}

function nfw_setting( name, fallback )
{
   var v = Settings.read( NFW_SETTINGS + name, DataType_String );
   return ( Settings.lastReadOK && v != null ) ? String( v ) : fallback;
}

function nfw_saveSetting( name, value )
{
   Settings.write( NFW_SETTINGS + name, DataType_String, String( value ) );
}

function NFWResultDialog( text )
{
   this.__base__ = Dialog;
   this.__base__();
   this.windowTitle = NFW_TITLE + " - result";

   this.box = new TextBox( this );
   this.box.readOnly = true;
   this.box.styleSheet = "pi--PixInsightConsole { font-family: Hack, DejaVu Sans Mono, Monospace; font-size: 10pt; }";
   this.box.setScaledMinSize( 860, 420 );
   this.box.text = "<raw>" + text + "</raw><beg>";

   var dlg = this;
   this.closeButton = new PushButton( this );
   this.closeButton.text = "Close";
   this.closeButton.icon = this.scaledResource( ":/icons/close.png" );
   this.closeButton.onClick = function() { dlg.ok(); };

   var buttons = new HorizontalSizer;
   buttons.addStretch();
   buttons.add( this.closeButton );

   this.sizer = new VerticalSizer;
   this.sizer.margin = 8;
   this.sizer.spacing = 8;
   this.sizer.add( this.box, 100 );
   this.sizer.add( buttons );
   this.adjustToContents();
}

NFWResultDialog.prototype = new Dialog;

function NFWDialog( state )
{
   this.__base__ = Dialog;
   this.__base__();
   var dlg = this;
   this.runState = state;
   this.windowTitle = NFW_TITLE + " " + NFW_VERSION;

   this.helpLabel = new Label( this );
   this.helpLabel.frameStyle = FrameStyle_Box;
   this.helpLabel.margin = 6;
   this.helpLabel.wordWrapping = true;
   this.helpLabel.useRichText = true;
   this.helpLabel.text = "<p><b>" + NFW_TITLE + "</b> measures the bandwidth of narrowband filters for SPCC's narrowband mode.</p>" +
      "<p>Add light subs of one target taken through the narrowband filters and through at least one of R, G, B or L, " +
      "with the same camera and telescope. Raw or calibrated subs both work; integrated masters do not. " +
      "Pick your broadband filters and camera below, as in SPCC, and press Measure. " +
      "A few subs per filter and night are measured, not all of them.</p>";

   // --- subs
   this.tree = new TreeBox( this );
   this.tree.multipleSelection = true;
   this.tree.rootDecoration = false;
   this.tree.alternateRowColor = true;
   this.tree.numberOfColumns = 7;
   this.tree.headerVisible = true;
   ["Filter", "FILTER keyword", "Exposure", "Night", "Altitude", "Target", "File"].forEach( function( t, i ) { dlg.tree.setHeaderText( i, t ); } );
   this.tree.setScaledMinSize( 860, 240 );

   function button( text, icon, tip, fn )
   {
      var b = new PushButton( dlg );
      b.text = text;
      if ( icon )
         b.icon = dlg.scaledResource( icon );
      b.toolTip = tip;
      b.onClick = fn;
      return b;
   }

   this.addFilesButton = button( "Add Files", ":/icons/add.png", "<p>Add light subs (XISF or FITS).</p>", function()
   {
      var d = new OpenFileDialog;
      d.multipleSelections = true;
      d.caption = NFW_TITLE + ": select light subs";
      d.filters = [["Image files", "*.xisf", "*.fit", "*.fits", "*.fts"]];
      d.initialPath = nfw_setting( "dir", "" );
      if ( d.execute() )
         dlg.addPaths( d.fileNames );
   } );
   this.addFolderButton = button( "Add Folder", ":/icons/folder-open.png", "<p>Add every XISF and FITS file in a folder and the folders inside it.</p>", function()
   {
      var d = new GetDirectoryDialog;
      d.caption = NFW_TITLE + ": select a folder of light subs";
      d.initialPath = nfw_setting( "dir", "" );
      if ( d.execute() )
      {
         var files = [];
         ["xisf", "fit", "fits", "fts"].forEach( function( e ) { files = files.concat( searchDirectory( d.directory + "/*." + e, true ) ); } );
         dlg.addPaths( files );
      }
   } );
   this.removeButton = button( "Remove", ":/icons/delete.png", "<p>Remove the selected rows.</p>", function()
   {
      var gone = dlg.tree.selectedNodes.map( function( n ) { return n.text( 6 ); } );
      dlg.runState.frames = dlg.runState.frames.filter( function( f ) { return gone.indexOf( f.path ) < 0; } );
      dlg.refreshList();
   } );
   this.clearButton = button( "Clear", ":/icons/clear.png", "<p>Remove all rows.</p>", function()
   {
      dlg.runState.frames = [];
      dlg.refreshList();
   } );

   this.setLabel = new Label( this );
   this.setLabel.text = "Selected rows are filter:";
   this.setLabel.textAlignment = TextAlign_Right | TextAlign_VertCenter;
   this.setCombo = new ComboBox( this );
   ["H-alpha", "OIII", "SII", "L", "R", "G", "B", "(not used)"].forEach( function( t ) { dlg.setCombo.addItem( t ); } );
   this.setCombo.toolTip = "<p>For subs whose FILTER keyword was not recognized (empty in the Filter column): " +
      "select their rows, choose the filter here and press Set.</p>";
   this.setButton = button( "Set", null, this.setCombo.toolTip, function()
   {
      var k = "HOSLRGB".charAt( dlg.setCombo.currentItem );
      var rows = dlg.tree.selectedNodes.map( function( n ) { return n.text( 6 ); } );
      var names = {};
      dlg.runState.frames.forEach( function( f ) { if ( rows.indexOf( f.path ) >= 0 ) names[f.filterName] = true; } );
      // the same FILTER keyword means the same filter in every row
      dlg.runState.frames.forEach( function( f ) { if ( f.filterName in names ) f.filter = k; } );
      dlg.refreshList();
   } );

   this.countLabel = new Label( this );
   this.countLabel.textAlignment = TextAlign_Left | TextAlign_VertCenter;

   var fileButtons = new HorizontalSizer;
   fileButtons.spacing = 6;
   fileButtons.add( this.addFilesButton );
   fileButtons.add( this.addFolderButton );
   fileButtons.add( this.removeButton );
   fileButtons.add( this.clearButton );
   fileButtons.addSpacing( 16 );
   fileButtons.add( this.setLabel );
   fileButtons.add( this.setCombo );
   fileButtons.add( this.setButton );
   fileButtons.addStretch();

   // --- filters and camera
   var labelWidth = this.font.width( "Camera (QE curve):" ) + 8;
   function row( text, tip )
   {
      var l = new Label( dlg );
      l.text = text;
      l.textAlignment = TextAlign_Right | TextAlign_VertCenter;
      l.setFixedWidth( labelWidth );
      var c = new ComboBox( dlg );
      c.toolTip = tip;
      c.setMinWidth( 420 );
      var s = new HorizontalSizer;
      s.spacing = 6;
      s.add( l );
      s.add( c, 100 );
      return { label: l, combo: c, sizer: s };
   }
   var tip = "<p>Your filter, as in SPCC's filter lists. Filters that are not in the list can be added to PixInsight's " +
      "filter database with the FilterGenerator script or SPCC's curve tools, or given as a text file below.</p>";
   this.curveRows = { R: row( "Red filter:", tip ), G: row( "Green filter:", tip ), B: row( "Blue filter:", tip ),
                 L: row( "Luminance filter:", tip ), Q: row( "Camera (QE curve):", "<p>The sensor, as in SPCC's QE curve list.</p>" ) };
   var db = state.database;
   "RGBLQ".split( "" ).forEach( function( k )
   {
      var c = dlg.curveRows[k].combo, wanted = nfw_setting( "curve" + k, k == "Q" ? NFW.QE : "" );
      c.addItem( "(not used)" );
      db.filter( function( f ) { return nfw_inList( f, k ); } ).forEach( function( f, i )
      {
         c.addItem( f.name );
         if ( f.name == wanted )
            c.currentItem = i + 1;
      } );
   } );
   // choosing a red filter selects the green and blue filters of the same set
   this.curveRows.R.combo.onItemSelected = function( index )
   {
      var name = dlg.curveRows.R.combo.itemText( index );
      if ( !/ R$/.test( name ) )
         return;
      ["G", "B"].forEach( function( k )
      {
         var c = dlg.curveRows[k].combo;
         for ( var i = 0; i < c.numberOfItems; ++i )
            if ( c.itemText( i ) == name.replace( / R$/, " " + k ) )
               c.currentItem = i;
      } );
   };

   this.fileLabel = new Label( this );
   this.fileLabel.text = "Curves from a file:";
   this.fileLabel.textAlignment = TextAlign_Right | TextAlign_VertCenter;
   this.fileLabel.setFixedWidth( labelWidth );
   this.fileEdit = new Edit( this );
   this.fileEdit.text = nfw_setting( "curveFile", "" );
   this.fileEdit.toolTip = "<p>Optional. A text file with lines <i>wavelength,R,G,B</i> or <i>wavelength,R,G,B,L</i> " +
      "(nm; transmission 0 to 1 or 0 to 100). It replaces the filter choices above.</p>";
   this.fileButton = new ToolButton( this );
   this.fileButton.icon = this.scaledResource( ":/icons/select-file.png" );
   this.fileButton.toolTip = this.fileEdit.toolTip;
   this.fileButton.onClick = function()
   {
      var d = new OpenFileDialog;
      d.caption = NFW_TITLE + ": select a filter curve file";
      d.filters = [["Text files", "*.txt", "*.csv"], ["Any file", "*"]];
      if ( d.execute() )
         dlg.fileEdit.text = d.fileName;
   };
   var fileRow = new HorizontalSizer;
   fileRow.spacing = 6;
   fileRow.add( this.fileLabel );
   fileRow.add( this.fileEdit, 100 );
   fileRow.add( this.fileButton );

   this.filterGroup = new GroupBox( this );
   this.filterGroup.title = "Broadband filters and camera";
   this.filterGroup.sizer = new VerticalSizer;
   this.filterGroup.sizer.margin = 6;
   this.filterGroup.sizer.spacing = 4;
   "RGBLQ".split( "" ).forEach( function( k ) { dlg.filterGroup.sizer.add( dlg.curveRows[k].sizer ); } );
   this.filterGroup.sizer.add( fileRow );

   // --- options
   function spin( text, tip, lo, hi, value )
   {
      var l = new Label( dlg );
      l.text = text;
      l.textAlignment = TextAlign_Right | TextAlign_VertCenter;
      var s = new SpinBox( dlg );
      s.minValue = lo;
      s.maxValue = hi;
      s.value = value;
      s.toolTip = tip;
      s.onValueUpdated = function() { dlg.updateCount(); };
      return { label: l, spin: s };
   }
   this.perNight = spin( "Subs per night:", "<p>Subs measured per filter and night: the ones highest in the sky.</p>", 1, 50, parseInt( nfw_setting( "perNight", "2" ) ) );
   this.nights = spin( "Nights:", "<p>Nights used per filter. Nights on which both a narrowband and a broadband filter were shot come first.</p>", 1, 50, parseInt( nfw_setting( "nights", "4" ) ) );
   this.minAlt = spin( "Lowest altitude:", "<p>Subs below this altitude in degrees are not measured.</p>", 0, 89, parseInt( nfw_setting( "minAlt", "35" ) ) );
   this.temperature = spin( "Star temperature (K, 0 = measure):", "<p>The colour of the field's stars as a blackbody temperature. " +
      "0 fits it to the ratios between the broadband filters, which is what you want unless only one broadband filter was shot.</p>", 0, 30000, 0 );
   this.temperature.spin.stepSize = 250;
   var options = new HorizontalSizer;
   options.spacing = 6;
   [this.perNight, this.nights, this.minAlt, this.temperature].forEach( function( o )
   {
      options.add( o.label );
      options.add( o.spin );
      options.addSpacing( 12 );
   } );
   options.addStretch();

   // --- buttons
   this.measureButton = button( "Measure", ":/icons/power.png", "<p>Measure the chosen subs. Progress is shown in the console.</p>", function()
   {
      var problem = dlg.findProblem();
      if ( problem )
      {
         ( new MessageBox( problem, NFW_TITLE, StdIcon_Error, StdButton_Ok ) ).execute();
         return;
      }
      dlg.ok();
   } );
   this.closeButton = button( "Close", ":/icons/close.png", "", function() { dlg.cancel(); } );
   var buttons = new HorizontalSizer;
   buttons.spacing = 6;
   buttons.add( this.countLabel, 100 );
   buttons.add( this.measureButton );
   buttons.add( this.closeButton );

   this.sizer = new VerticalSizer;
   this.sizer.margin = 8;
   this.sizer.spacing = 8;
   this.sizer.add( this.helpLabel );
   this.sizer.add( this.tree, 100 );
   this.sizer.add( fileButtons );
   this.sizer.add( this.filterGroup );
   this.sizer.add( options );
   this.sizer.add( buttons );

   // Reads the headers of new files and adds the light frames.
   this.addPaths = function( paths )
   {
      var have = {}, skipped = { other: 0, colour: 0, bad: 0 };
      dlg.runState.frames.forEach( function( f ) { have[f.path] = true; } );
      console.show();
      for ( var i = 0; i < paths.length; ++i )
      {
         if ( have[paths[i]] )
            continue;
         if ( i % 25 == 0 )
         {
            console.writeln( format( "<end><cbr>reading headers: %d of %d", i, paths.length ) );
            processEvents();
         }
         try
         {
            var f = nfw_readHeader( paths[i] );
            if ( !f.light )
               ++skipped.other;
            else if ( f.colour )
               ++skipped.colour;
            else
            {
               dlg.runState.frames.push( f );
               have[f.path] = true;
            }
         }
         catch ( x )
         {
            ++skipped.bad;
         }
      }
      if ( paths.length > 0 )
         nfw_saveSetting( "dir", File.extractDrive( paths[0] ) + File.extractDirectory( paths[0] ) );
      var notes = [];
      if ( skipped.other ) notes.push( skipped.other + " files that are not light subs" );
      if ( skipped.colour ) notes.push( skipped.colour + " colour subs (mono cameras only)" );
      if ( skipped.bad ) notes.push( skipped.bad + " files that could not be read" );
      if ( notes.length )
         console.warningln( "left out: " + notes.join( ", " ) );
      dlg.refreshList();
   };

   this.readOptions = function()
   {
      return { perNight: dlg.perNight.spin.value, nights: dlg.nights.spin.value, minAlt: dlg.minAlt.spin.value,
               temperature: dlg.temperature.spin.value };
   };

   // Fills the list and the count line.
   this.refreshList = function()
   {
      var frames = dlg.runState.frames;
      nfw_groupFields( frames );
      dlg.tree.clear();
      frames.forEach( function( f )
      {
         var n = new TreeBoxNode( dlg.tree );
         n.setText( 0, f.filter ? ( NFW.NAMES[f.filter] || f.filter ) : "" );
         n.setText( 1, f.filterName );
         n.setText( 2, f.exp ? format( "%.0f s", f.exp ) : "" );
         n.setText( 3, f.night );
         n.setText( 4, f.alt != null ? format( "%.0f", f.alt ) : "" );
         n.setText( 5, f.field || "" );
         n.setText( 6, f.path );
      } );
      for ( var c = 0; c < 6; ++c )
         dlg.tree.adjustColumnWidthToContents( c );
      dlg.updateCount();
   };

   this.updateCount = function()
   {
      var frames = dlg.runState.frames, j = dlg.readOptions();
      var chosen = nfw_choose( frames, j.perNight, j.nights, j.minAlt );
      var unknown = frames.filter( function( f ) { return !f.filter; } ).length;
      dlg.countLabel.text = frames.length + " subs, " + chosen.length + " will be measured" +
         ( unknown ? "; " + unknown + " with a FILTER keyword that was not recognized" : "" );
   };

   // The curves chosen: { curves, curveNames, qe, qeName }. Throws with a message for the user.
   this.chosenCurves = function()
   {
      var out = { curves: {}, curveNames: {}, qe: null, qeName: "" };
      var file = dlg.fileEdit.text.trim();
      if ( file.length > 0 )
      {
         if ( !File.exists( file ) )
            throw new Error( "The curve file does not exist: " + file );
         var c = nfw_readCurveFile( file );
         if ( !c.R )
            throw new Error( "The curve file needs lines wavelength,R,G,B or wavelength,R,G,B,L: " + file );
         for ( var k in c )
         {
            out.curves[k] = nfw_curve( c[k] );
            out.curveNames[k] = File.extractNameAndExtension( file );
         }
      }
      "RGBLQ".split( "" ).forEach( function( k )
      {
         var combo = dlg.curveRows[k].combo;
         if ( combo.currentItem <= 0 || ( k != "Q" && nfw_has( out.curves, k ) ) )
            return;
         var name = combo.itemText( combo.currentItem );
         var f = dlg.runState.database.filter( function( f ) { return nfw_inList( f, k ) && f.name == name; } )[0];
         if ( k == "Q" )
         {
            out.qe = nfw_curve( f.data );
            out.qeName = name;
         }
         else
         {
            out.curves[k] = nfw_curve( f.data );
            out.curveNames[k] = name;
         }
      } );
      return out;
   };

   // What stops a run, as text, or "".
   this.findProblem = function()
   {
      var c;
      try
      {
         c = dlg.chosenCurves();
      }
      catch ( x )
      {
         return x.message;
      }
      if ( !c.qe )
         return "Choose the camera's QE curve.";
      if ( Object.keys( c.curves ).length == 0 )
         return "Choose at least one broadband filter, or give a curve file.";
      var have = {};
      dlg.runState.frames.forEach( function( f ) { if ( f.filter ) have[f.filter] = true; } );
      if ( !( have.H || have.O || have.S ) )
         return "There are no narrowband subs in the list.";
      if ( !Object.keys( c.curves ).some( function( k ) { return nfw_has( have, k ); } ) )
         return "There are no subs through a broadband filter that has a curve chosen.";
      return "";
   };

   this.saveSettings = function()
   {
      "RGBLQ".split( "" ).forEach( function( k )
      {
         var combo = dlg.curveRows[k].combo;
         nfw_saveSetting( "curve" + k, combo.currentItem > 0 ? combo.itemText( combo.currentItem ) : "" );
      } );
      nfw_saveSetting( "curveFile", dlg.fileEdit.text.trim() );
      nfw_saveSetting( "perNight", dlg.perNight.spin.value );
      nfw_saveSetting( "nights", dlg.nights.spin.value );
      nfw_saveSetting( "minAlt", dlg.minAlt.spin.value );
   };

   this.refreshList();
   this.adjustToContents();
}

NFWDialog.prototype = new Dialog;

// ---------------------------------------------------------------------------
// Entry points
// ---------------------------------------------------------------------------

function nfw_argument( name )
{
   for ( var i = 0; i < jsArguments.length; ++i )
   {
      var a = String( jsArguments[i] );
      if ( a.indexOf( name + "=" ) == 0 )
         return a.substring( name.length + 1 );
   }
   return null;
}

// Builds both dialogs without showing them and calls the dialog's own handlers, for the batch run below.
function nfw_dialogCheck( job, db, log )
{
   function step( name, fn )
   {
      try
      {
         log.push( "dialog " + name + ": " + fn() );
      }
      catch ( x )
      {
         log.push( "dialog " + name + " FAILED: " + x );
      }
   }
   var d, r;
   step( "build", function() { d = new NFWDialog( { frames: [], database: db } ); return d.countLabel.text; } );
   step( "add files", function() { d.addPaths( job.files.slice( 0, 30 ) ); d.addPaths( job.files.slice( 20, 40 ) ); return d.countLabel.text + "; rows " + d.tree.numberOfChildren; } );
   step( "choose red", function()
   {
      var c = d.curveRows.R.combo;
      for ( var i = 0; i < c.numberOfItems; ++i )
         if ( c.itemText( i ) == "Astronomik Deep Sky R" )
         {
            c.currentItem = i;
            c.onItemSelected( i );
         }
      return ["R", "G", "B", "L", "Q"].map( function( k ) { var c = d.curveRows[k].combo; return c.itemText( c.currentItem ) + " (of " + c.numberOfItems + ")"; } ).join( " | " );
   } );
   step( "curves", function() { var c = d.chosenCurves(); return Object.keys( c.curves ).join( "" ) + " " + c.qeName + "; problem '" + d.findProblem() + "'"; } );
   step( "set filter", function()
   {
      var before = d.tree.child( 0 ).text( 0 );
      d.tree.child( 0 ).selected = true;
      d.setCombo.currentItem = 7;
      d.setButton.onClick();
      var mid = d.countLabel.text;
      d.tree.child( 0 ).selected = true;
      d.setCombo.currentItem = "HOSLRGB".indexOf( nfw_canonical( d.tree.child( 0 ).text( 1 ) ) );
      d.setButton.onClick();
      return before + " -> '" + mid + "' -> " + d.tree.child( 0 ).text( 0 );
   } );
   step( "options", function() { d.nights.spin.value = 1; d.updateCount(); var t = d.countLabel.text; d.nights.spin.value = 4; d.updateCount(); return t; } );
   step( "remove", function() { d.tree.child( 0 ).selected = true; d.tree.child( 1 ).selected = true; d.removeButton.onClick(); return d.countLabel.text; } );
   step( "settings", function()
   {
      nfw_saveSetting( "selfcheck", "a b" );
      var v = nfw_setting( "selfcheck", "" ) + "/" + nfw_setting( "nothing here", "fallback" );
      Settings.remove( NFW_SETTINGS + "selfcheck" );
      return v;
   } );
   step( "result", function() { r = new NFWResultDialog( "Bandwidths for SPCC (narrowband filters working mode):\n  H-alpha  wavelength 656.3 nm   bandwidth 3.3 nm   (one estimate)\n\nfield Test <1>\n  filter   against  nights       stars   flux ratio   width" ); return "built"; } );
   if ( job.pictures )
      step( "pictures", function()
      {
         d.render().save( job.pictures + "/dialog.png" );
         r.render().save( job.pictures + "/result.png" );
         return "saved";
      } );
   step( "clear", function() { d.clearButton.onClick(); return d.countLabel.text; } );
}

// Without the dialog, for testing:
//    PixInsight.exe -n --automation-mode --force-exit -r=<this file>,job=<job file>
// PixInsight splits the arguments at commas, so neither path may contain one. The job file is JSON:
//    files        the subs
//    curveFile    a curve text file, or
//    filters      { "R": "<name in the filter database>", "G": ..., "B": ..., "L": ... }
//    qe           name of the QE curve (default Sony IMX411/455/461/533/571)
//    perNight, nights, minAlt, temperature    as in the dialog
//    dialog       true to build the dialogs and call their handlers without showing them
//    pictures     a folder for a picture of each dialog
//    result       the file that gets { ok, text, final, error, log, seconds } as JSON
function nfw_batch( jobPath )
{
   var job = JSON.parse( File.readTextFile( jobPath ) );
   var res = { ok: false, text: "", final: {}, error: null, log: [], seconds: 0 };
   var t0 = Date.now();
   var logging = false;
   try
   {
      console.beginLog();
      logging = true;
   }
   catch ( x )
   {
   }
   try
   {
      var db = nfw_filterSet();
      var named = function( channel, name )
      {
         var f = db.filter( function( f ) { return nfw_inList( f, channel ) && f.name == name; } )[0];
         if ( !f )
            throw new Error( "no " + channel + " curve named " + name );
         return nfw_curve( f.data );
      };
      var run = { frames: [], curves: {}, curveNames: {}, perNight: job.perNight || 2, nights: job.nights || 4,
                  minAlt: ( job.minAlt != null ) ? job.minAlt : 35, temperature: job.temperature || 0 };
      if ( job.curveFile )
      {
         var c = nfw_readCurveFile( job.curveFile );
         for ( var k in c )
         {
            run.curves[k] = nfw_curve( c[k] );
            run.curveNames[k] = File.extractNameAndExtension( job.curveFile );
         }
      }
      for ( var k in ( job.filters || {} ) )
      {
         run.curves[k] = named( k, job.filters[k] );
         run.curveNames[k] = job.filters[k];
      }
      run.qeName = job.qe || NFW.QE;
      run.qe = named( "Q", run.qeName );
      job.files.forEach( function( p )
      {
         var f = nfw_readHeader( p );
         if ( f.light && !f.colour )
            run.frames.push( f );
      } );
      nfw_groupFields( run.frames );
      if ( job.dialog )
         nfw_dialogCheck( job, db, res.log );
      var out = nfw_run( run, function( s ) { res.log.push( s ); console.writeln( s ); processEvents(); } );
      res.ok = out.ok;
      res.text = out.text;
      res.final = out.final;
   }
   catch ( x )
   {
      res.error = String( x ) + ( x.stack ? "\n" + x.stack : "" );
   }
   res.seconds = Math.round( ( Date.now() - t0 )/1000 );
   if ( logging )
      try
      {
         // the console text of the run, so that a test can look for script warnings
         var r = console.endLog();
         var text = ( typeof r == "string" ) ? r : ( r.utf8ToString ? r.utf8ToString() : r.toString() );
         res.console = String( text ).replace( /<[^>]*>/g, "" ).replace( /\x1b\[[0-9;]*[A-Za-z]/g, "" )
                                     .replace( /&nbsp;/g, " " ).replace( /\r/g, "" );
      }
      catch ( x )
      {
      }
   File.writeTextFile( job.result, JSON.stringify( res, null, 1 ) );
}

function nfw_main()
{
   var jobPath = nfw_argument( "job" );
   if ( jobPath )
   {
      nfw_batch( jobPath );
      return;
   }

   var state = { frames: [], database: nfw_filterSet() };
   var dialog = new NFWDialog( state );
   for ( ;; )
   {
      if ( !dialog.execute() )
         break;
      dialog.saveSettings();
      var job = dialog.readOptions(), c = dialog.chosenCurves();
      job.frames = state.frames;
      job.curves = c.curves;
      job.curveNames = c.curveNames;
      job.qe = c.qe;
      job.qeName = c.qeName;

      console.show();
      console.abortEnabled = true;
      console.noteln( "<end><cbr><br>" + NFW_TITLE + " " + NFW_VERSION );
      var result = null, t0 = Date.now();
      try
      {
         result = nfw_run( job, function( s ) { console.writeln( "<raw>" + s + "</raw>" ); processEvents(); } );
      }
      catch ( x )
      {
         console.criticalln( "<end><cbr>" + x.message );
      }
      console.abortEnabled = false;
      if ( result )
      {
         console.writeln( format( "%.0f s", ( Date.now() - t0 )/1000 ) );
         ( new NFWResultDialog( result.summary ) ).execute();
      }
   }
}

nfw_main();
