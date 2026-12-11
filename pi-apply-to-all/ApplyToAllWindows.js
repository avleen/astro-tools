// ApplyToAllWindows.js
//
// Applies one process icon to many open image windows, one after another.
// Pick the icon, tick the windows, press Apply.
//
// Install: Script > Feature Scripts... > Add, choose this file's folder.
// It then appears as Script > Utilities > ApplyToAllWindows.
// Or run it once with Script > Execute Script File...

#feature-id    ApplyToAllWindows : Utilities > ApplyToAllWindows
#feature-info  Applies a process icon to every selected open image window, \
               one at a time. Each window keeps its own undo step.

#include <pjsr/DataType.jsh>
#include <pjsr/Sizer.jsh>
#include <pjsr/StdButton.jsh>
#include <pjsr/StdIcon.jsh>
#include <pjsr/TextAlign.jsh>

#define ATA_TITLE        "ApplyToAllWindows"
#define ATA_VERSION      "1.0.0"
#define ATA_SETTINGS_KEY "ApplyToAllWindows/lastIcon"

// The main views of all open image windows, in window order.
function ata_openViews()
{
   var views = [];
   var windows = ImageWindow.windows;
   for ( var i = 0; i < windows.length; ++i )
      if ( !windows[i].isNull )
         views.push( windows[i].mainView );
   return views;
}

// Runs the process instance P on each view in turn.
// Returns { done: [ids], skipped: [ids], failed: [ids], aborted: bool }.
function ata_applyToViews( P, views )
{
   var result = { done: [], skipped: [], failed: [], aborted: false };

   console.abortEnabled = true;

   for ( var i = 0; i < views.length; ++i )
   {
      var view = views[i];
      var id = view.id;

      processEvents();
      if ( console.abortRequested )
      {
         result.aborted = true;
         break;
      }

      console.noteln( format( "<end><cbr><br>* [%d/%d] %s", i + 1, views.length, id ) );

      if ( !P.canExecuteOn( view ) )
      {
         console.warningln( "** Skipped: this process can't run on " + id );
         result.skipped.push( id );
         continue;
      }

      try
      {
         if ( P.executeOn( view ) ) // swap file on, so each window gets an undo step
            result.done.push( id );
         else
         {
            console.criticalln( "*** Failed on " + id );
            result.failed.push( id );
         }
      }
      catch ( error )
      {
         console.criticalln( "*** Failed on " + id + ": " + error.toString() );
         result.failed.push( id );
         // An abort inside the process arrives here as an error.
         if ( console.abortRequested )
         {
            result.aborted = true;
            break;
         }
      }
   }

   console.abortEnabled = false;
   return result;
}

function ata_summary( result, total )
{
   var lines = [];
   lines.push( format( "Applied to %d of %d windows.", result.done.length, total ) );
   if ( result.skipped.length > 0 )
      lines.push( "Skipped (process can't run on them): " + result.skipped.join( ", " ) );
   if ( result.failed.length > 0 )
      lines.push( "Failed: " + result.failed.join( ", " ) );
   if ( result.aborted )
      lines.push( "Stopped early: aborted." );
   return lines;
}

function ApplyToAllDialog( iconIds, views )
{
   this.__base__ = Dialog;
   this.__base__();

   var dialog = this;

   this.iconIds = iconIds;
   this.views = views;

   // --- process icon ---

   this.iconLabel = new Label( this );
   this.iconLabel.text = "Process icon:";
   this.iconLabel.textAlignment = TextAlign_Right | TextAlign_VertCenter;

   this.iconCombo = new ComboBox( this );
   this.iconCombo.toolTip = "<p>The process icon to apply. Icons from all workspaces are listed.</p>";
   var lastIcon = Settings.read( ATA_SETTINGS_KEY, DataType_String );
   for ( var i = 0; i < iconIds.length; ++i )
   {
      var processId = "";
      try
      {
         processId = ProcessInstance.fromIcon( iconIds[i] ).processId();
      }
      catch ( error )
      {
      }
      this.iconCombo.addItem( processId.length > 0 ? iconIds[i] + "  (" + processId + ")" : iconIds[i] );
      if ( iconIds[i] == lastIcon )
         this.iconCombo.currentItem = i;
   }

   this.iconSizer = new HorizontalSizer;
   this.iconSizer.spacing = 6;
   this.iconSizer.add( this.iconLabel );
   this.iconSizer.add( this.iconCombo, 100 );

   // --- windows ---

   this.tree = new TreeBox( this );
   this.tree.alternateRowColor = true;
   this.tree.rootDecoration = false;
   this.tree.numberOfColumns = 2;
   this.tree.setHeaderText( 0, "Window" );
   this.tree.setHeaderText( 1, "Image" );
   this.tree.setMinSize( 420, 320 );
   for ( var i = 0; i < views.length; ++i )
   {
      var image = views[i].image;
      var node = new TreeBoxNode( this.tree );
      node.checkable = true;
      node.checked = true;
      node.setText( 0, views[i].id );
      node.setText( 1, format( "%d x %d, %s", image.width, image.height,
                               image.isColor ? "colour" : "mono" ) );
   }
   this.tree.adjustColumnWidthToContents( 0 );

   this.countLabel = new Label( this );
   this.updateCount = function()
   {
      var n = 0;
      for ( var i = 0; i < dialog.tree.numberOfChildren; ++i )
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
      for ( var i = 0; i < dialog.tree.numberOfChildren; ++i )
      {
         var node = dialog.tree.child( i );
         node.checked = (how == "all") ? true : (how == "none") ? false : !node.checked;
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

   this.selectSizer = new HorizontalSizer;
   this.selectSizer.spacing = 6;
   this.selectSizer.add( this.allButton );
   this.selectSizer.add( this.noneButton );
   this.selectSizer.add( this.invertButton );
   this.selectSizer.addSpacing( 8 );
   this.selectSizer.add( this.countLabel );
   this.selectSizer.addStretch();

   // --- buttons ---

   this.okButton = new PushButton( this );
   this.okButton.text = "Apply";
   this.okButton.icon = this.scaledResource( ":/icons/ok.png" );
   this.okButton.onClick = function()
   {
      if ( dialog.selectedViews().length == 0 )
      {
         (new MessageBox( "No windows are selected.", ATA_TITLE,
                          StdIcon_Warning, StdButton_Ok )).execute();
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
   this.sizer.add( this.iconSizer );
   this.sizer.add( this.tree, 100 );
   this.sizer.add( this.selectSizer );
   this.sizer.addSpacing( 4 );
   this.sizer.add( this.buttonSizer );

   this.windowTitle = ATA_TITLE + " " + ATA_VERSION;
   this.updateCount();
   this.adjustToContents();

   this.selectedIconId = function()
   {
      return dialog.iconIds[dialog.iconCombo.currentItem];
   };

   this.selectedViews = function()
   {
      var selected = [];
      for ( var i = 0; i < dialog.tree.numberOfChildren; ++i )
         if ( dialog.tree.child( i ).checked )
            selected.push( dialog.views[i] );
      return selected;
   };
}

ApplyToAllDialog.prototype = new Dialog;

function ata_main()
{
   var iconIds = ProcessInstance.icons();
   if ( iconIds.length == 0 )
   {
      (new MessageBox( "There are no process icons. Drag the process's blue triangle " +
                       "to the workspace to make one, then run this script again.",
                       ATA_TITLE, StdIcon_Error, StdButton_Ok )).execute();
      return;
   }
   iconIds.sort();

   var views = ata_openViews();
   if ( views.length == 0 )
   {
      (new MessageBox( "There are no open image windows.",
                       ATA_TITLE, StdIcon_Error, StdButton_Ok )).execute();
      return;
   }

   var dialog = new ApplyToAllDialog( iconIds, views );
   if ( !dialog.execute() )
      return;

   var iconId = dialog.selectedIconId();
   var selected = dialog.selectedViews();
   Settings.write( ATA_SETTINGS_KEY, DataType_String, iconId );

   var P = ProcessInstance.fromIcon( iconId );
   if ( P == null )
      throw new Error( "Can't read the process icon " + iconId );

   console.show();
   console.noteln( "<end><cbr><br>" + ATA_TITLE + ": applying " + iconId +
                   " (" + P.processId() + ") to " + selected.length + " windows" );

   var result = ata_applyToViews( P, selected );

   var lines = ata_summary( result, selected.length );
   console.noteln( "<end><cbr><br>" + ATA_TITLE + ":" );
   for ( var i = 0; i < lines.length; ++i )
      console.writeln( lines[i] );
}

#ifndef ATA_NO_MAIN
ata_main();
#endif
