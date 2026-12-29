#engine v8

// SolveAllWindows.js
//
// Plate-solves many open image windows, one after another, with
// PixInsight's own ImageSolver engine. Tick the windows, press Solve.
//
// Each solved window gets the astrometric solution PixInsight's tools read
// (SPCC, SPFC, MGC, AnnotateImage, AstrometricRegistration...). It is saved
// in the file when the window is saved as XISF.
//
// Install: Script > Feature Scripts... > Add, choose this file's folder.
// It then appears as Script > Utilities > SolveAllWindows.
// Or run it once with Script > Execute Script File...

#feature-id    SolveAllWindows : Utilities > SolveAllWindows
#feature-info  Plate-solves every selected open image window with the \
               ImageSolver engine, one at a time. Each window keeps its own \
               undo step.

#define SAW_TITLE         "SolveAllWindows"
#define SAW_VERSION       "1.0.0"
#define SAW_SETTINGS_SAVE "SolveAllWindows/saveFiles"

// The ImageSolver engine is a PJSR library since ImageSolver 6.6.2
// (PixInsight 1.9.6). Its catalogs need these two macros. Using ImageSolver's
// own settings module means its catalog setup applies here too.
#define TITLE           SAW_TITLE
#define SETTINGS_MODULE "ImageSolver"

CoreApplication.ensureMinimumVersion( 1, 9, 6 );

#include <pjsr/utility/ScriptErrors.js>
#include <pjsr/astrometry/ImageSolverEngine.js>

// All open image windows, in window order.
function saw_openWindows()
{
   let windows = [];
   for ( let w of ImageWindow.windows )
      if ( !w.isNull )
         windows.push( w );
   return windows;
}

// True if the window came from an XISF file, the only format that can hold
// the astrometric solution.
function saw_hasXisfFile( window )
{
   return window.filePath.length > 0 &&
          File.extractExtension( window.filePath ).toLowerCase() == ".xisf";
}

// Solves one window. Throws if it can't be solved.
// Returns { ra, dec, scale } of the solution: degrees, degrees, arcsec/pixel.
function saw_solveWindow( window )
{
   // A new engine per window, so nothing is carried over from the last one.
   // It starts from the settings last used in the ImageSolver script, and
   // takes the starting coordinates and image scale from this image.
   let engine = new ImageSolver;
   engine.interactive = false; // never open a dialog in the middle of a batch
   engine.initialize( window, false/*prioritizeSettings*/ );

   // No extra windows or files per image.
   let cfg = engine.solverCfg;
   cfg.showStars = false;
   cfg.showStarMatches = false;
   cfg.showSimplifiedSurfaces = false;
   cfg.showDistortion = false;
   cfg.generateErrorImg = false;
   cfg.generateDistortModel = false;

   // Writes the keywords and the solution properties to the window, as one
   // undo step.
   engine.solveImage( window );

   if ( !window.hasAstrometricSolution )
      throw new Error( "The solver finished but the window has no astrometric solution." );

   return { ra: engine.metadata.ra,
            dec: engine.metadata.dec,
            scale: engine.metadata.resolution * 3600 };
}

// Solves each window in turn. With saveFiles, a solved window that came from
// an XISF file is saved back to that file.
// Returns { solved: [{id, ra, dec, scale}], failed: [{id, message}],
//           saved: [ids], notSaved: [ids], aborted: bool }.
function saw_solveWindows( windows, saveFiles )
{
   let result = { solved: [], failed: [], saved: [], notSaved: [], aborted: false };

   console.abortEnabled = true;

   for ( let i = 0; i < windows.length; ++i )
   {
      let window = windows[i];
      let id = window.mainView.id;

      CoreApplication.processEvents();
      if ( console.abortRequested )
      {
         result.aborted = true;
         break;
      }

      console.noteln( format( "<end><cbr><br>* [%d/%d] %s", i + 1, windows.length, id ) );

      try
      {
         let s = saw_solveWindow( window );
         result.solved.push( { id: id, ra: s.ra, dec: s.dec, scale: s.scale } );
      }
      catch ( error )
      {
         // An abort inside the solver arrives here as an error.
         if ( ScriptErrors.isAbort( error ) )
         {
            result.aborted = true;
            break;
         }
         let message = ScriptErrors.message( error );
         console.criticalln( "<end><cbr>*** Failed on " + id + ": <raw>" + message + "</raw>" );
         result.failed.push( { id: id, message: message } );
         continue;
      }

      if ( saveFiles )
      {
         if ( !saw_hasXisfFile( window ) )
         {
            result.notSaved.push( id );
            continue;
         }
         try
         {
            window.saveAs( window.filePath,
                           false/*queryOptions*/,
                           false/*allowMessages*/,
                           true/*strict*/,
                           false/*verifyOverwrite*/ );
            console.writeln( "<end><cbr>Saved <raw>" + window.filePath + "</raw>" );
            result.saved.push( id );
         }
         catch ( error )
         {
            console.criticalln( "<end><cbr>*** Can't save " + id + ": <raw>" +
                                ScriptErrors.message( error ) + "</raw>" );
            result.notSaved.push( id );
         }
      }
   }

   console.abortEnabled = false;
   return result;
}

function saw_summary( result, total, saveFiles )
{
   let lines = [];
   lines.push( format( "Solved %d of %d windows.", result.solved.length, total ) );
   for ( let s of result.solved )
      lines.push( format( "   %s: RA %s  Dec %s  %.3f arcsec/px", s.id,
                          DMSangle.FromAngle( s.ra/15 ).ToString( true/*hours*/ ),
                          DMSangle.FromAngle( s.dec ).ToString(),
                          s.scale ) );
   if ( result.failed.length > 0 )
   {
      lines.push( "Failed:" );
      for ( let f of result.failed )
         lines.push( "   " + f.id + ": " + f.message );
   }
   if ( saveFiles )
   {
      lines.push( format( "Saved %d files.", result.saved.length ) );
      if ( result.notSaved.length > 0 )
         lines.push( "Solved but not saved (no XISF file, or the save failed): " +
                     result.notSaved.join( ", " ) );
   }
   if ( result.aborted )
      lines.push( "Stopped early: aborted." );
   return lines;
}

class SolveAllDialog extends Dialog
{
   constructor( windows )
   {
      super();

      let dialog = this;

      this.windows = windows;

      // --- windows ---

      this.tree = new TreeBox( this );
      this.tree.alternateRowColor = true;
      this.tree.rootDecoration = false;
      this.tree.numberOfColumns = 4;
      this.tree.setHeaderText( 0, "Window" );
      this.tree.setHeaderText( 1, "Image" );
      this.tree.setHeaderText( 2, "Solved" );
      this.tree.setHeaderText( 3, "File" );
      this.tree.setScaledMinSize( 560, 320 );
      for ( let w of windows )
      {
         let image = w.mainView.image;
         let node = new TreeBoxNode( this.tree );
         node.checkable = true;
         node.checked = true;
         node.setText( 0, w.mainView.id );
         node.setText( 1, format( "%d x %d, %s", image.width, image.height,
                                  image.isColor ? "colour" : "mono" ) );
         node.setText( 2, w.hasAstrometricSolution ? "yes" : "no" );
         node.setText( 3, w.filePath.length > 0 ? File.extractNameAndExtension( w.filePath ) : "(none)" );
      }
      for ( let c = 0; c < 4; ++c )
         this.tree.adjustColumnWidthToContents( c );

      this.countLabel = new Label( this );
      this.updateCount = function()
      {
         let n = 0;
         for ( let i = 0; i < dialog.tree.numberOfChildren; ++i )
            if ( dialog.tree.child( i ).checked )
               ++n;
         dialog.countLabel.text = format( "%d of %d selected", n, dialog.tree.numberOfChildren );
      };
      this.tree.onNodeUpdated = function()
      {
         dialog.updateCount();
      };

      this.setChecks = function( how )
      {
         for ( let i = 0; i < dialog.tree.numberOfChildren; ++i )
         {
            let node = dialog.tree.child( i );
            node.checked = (how == "all") ? true :
                           (how == "none") ? false :
                           (how == "unsolved") ? !dialog.windows[i].hasAstrometricSolution :
                           !node.checked;
         }
         dialog.updateCount();
      };

      this.allButton = new PushButton( this );
      this.allButton.text = "All";
      this.allButton.onClick = function() { dialog.setChecks( "all" ); };

      this.noneButton = new PushButton( this );
      this.noneButton.text = "None";
      this.noneButton.onClick = function() { dialog.setChecks( "none" ); };

      this.invertButton = new PushButton( this );
      this.invertButton.text = "Invert";
      this.invertButton.onClick = function() { dialog.setChecks( "invert" ); };

      this.unsolvedButton = new PushButton( this );
      this.unsolvedButton.text = "Unsolved";
      this.unsolvedButton.toolTip = "<p>Tick only the windows that have no astrometric solution yet.</p>";
      this.unsolvedButton.onClick = function() { dialog.setChecks( "unsolved" ); };

      this.selectSizer = new HorizontalSizer;
      this.selectSizer.spacing = 6;
      this.selectSizer.add( this.allButton );
      this.selectSizer.add( this.noneButton );
      this.selectSizer.add( this.invertButton );
      this.selectSizer.add( this.unsolvedButton );
      this.selectSizer.addSpacing( 8 );
      this.selectSizer.add( this.countLabel );
      this.selectSizer.addStretch();

      // --- options ---

      this.saveCheckBox = new CheckBox( this );
      this.saveCheckBox.text = "Save each solved window to its XISF file";
      this.saveCheckBox.toolTip =
         "<p>After a window is solved, save it over the XISF file it was opened from, " +
         "so the solution is in the file. The file gets the window as it is now, " +
         "including any other changes made since it was opened.</p>" +
         "<p>Windows with no file, or with a file in another format, are solved but not saved: " +
         "only XISF can hold the solution.</p>" +
         "<p>Off: the windows are changed in memory only.</p>";
      let saved = Settings.read( SAW_SETTINGS_SAVE, DataType.Boolean );
      this.saveCheckBox.checked = Settings.lastReadOK && saved === true;

      // --- buttons ---

      this.okButton = new PushButton( this );
      this.okButton.text = "Solve";
      this.okButton.icon = this.scaledResource( ":/icons/ok.png" );
      this.okButton.onClick = function()
      {
         if ( dialog.selectedWindows().length == 0 )
         {
            (new MessageBox( "No windows are selected.", SAW_TITLE,
                             StdIcon.Warning, StdButton.Ok )).execute();
            return;
         }
         dialog.ok();
      };

      this.cancelButton = new PushButton( this );
      this.cancelButton.text = "Cancel";
      this.cancelButton.icon = this.scaledResource( ":/icons/cancel.png" );
      this.cancelButton.onClick = function() { dialog.cancel(); };

      this.buttonSizer = new HorizontalSizer;
      this.buttonSizer.spacing = 6;
      this.buttonSizer.addStretch();
      this.buttonSizer.add( this.okButton );
      this.buttonSizer.add( this.cancelButton );

      // --- layout ---

      this.sizer = new VerticalSizer;
      this.sizer.margin = 8;
      this.sizer.spacing = 6;
      this.sizer.add( this.tree, 100 );
      this.sizer.add( this.selectSizer );
      this.sizer.add( this.saveCheckBox );
      this.sizer.addSpacing( 4 );
      this.sizer.add( this.buttonSizer );

      this.windowTitle = SAW_TITLE + " " + SAW_VERSION;
      this.userResizable = true;
      this.updateCount();
      this.adjustToContents();
   }

   selectedWindows()
   {
      let selected = [];
      for ( let i = 0; i < this.tree.numberOfChildren; ++i )
         if ( this.tree.child( i ).checked )
            selected.push( this.windows[i] );
      return selected;
   }
}

function saw_main()
{
   let windows = saw_openWindows();
   if ( windows.length == 0 )
   {
      (new MessageBox( "There are no open image windows.",
                       SAW_TITLE, StdIcon.Error, StdButton.Ok )).execute();
      return;
   }

   let dialog = new SolveAllDialog( windows );
   if ( !dialog.execute() )
      return;

   let selected = dialog.selectedWindows();
   let saveFiles = dialog.saveCheckBox.checked;
   Settings.write( SAW_SETTINGS_SAVE, DataType.Boolean, saveFiles );

   console.show();
   console.noteln( "<end><cbr><br>" + SAW_TITLE + ": solving " + selected.length +
                   " windows with ImageSolver engine " + __PJSR_IMAGE_SOLVER_VERSION );

   let result = saw_solveWindows( selected, saveFiles );

   console.noteln( "<end><cbr><br>" + SAW_TITLE + ":" );
   for ( let line of saw_summary( result, selected.length, saveFiles ) )
      console.writeln( "<raw>" + line + "</raw>" );
}

#ifndef SAW_NO_MAIN
saw_main();
#endif
