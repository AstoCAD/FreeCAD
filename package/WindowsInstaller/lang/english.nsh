/*
AstoCAD Installer Language File
Language: English
*/

!insertmacro LANGFILE_EXT "English"

${LangFileString} TEXT_INSTALL_CURRENTUSER "(Installed for Current User)"

${LangFileString} TEXT_WELCOME "This wizard will guide you through the installation of $(^NameDA). $\r$\n\
				$\r$\n\
				$_CLICK"

#${LangFileString} TEXT_CONFIGURE_PYTHON "Compiling Python scripts..."

${LangFileString} TEXT_FINISH_DESKTOP "Create desktop shortcut"
${LangFileString} TEXT_FINISH_WEBSITE "Visit AstoCAD.com/ for the latest news, support and tips"

#${LangFileString} FileTypeTitle "AstoCAD-Document"

#${LangFileString} SecAllUsersTitle "Install for all users?"
${LangFileString} SecFileAssocTitle "File associations"
${LangFileString} SecDesktopTitle "Desktop icon"

${LangFileString} SecCoreDescription "The AstoCAD files."
#${LangFileString} SecAllUsersDescription "Install AstoCAD for all users or just the current user."
${LangFileString} SecFileAssocDescription "Files with a .FCStd extension will automatically open in AstoCAD."
${LangFileString} SecDesktopDescription "A AstoCAD icon on the desktop."
#${LangFileString} SecDictionaries "Dictionaries"
#${LangFileString} SecDictionariesDescription "Spell-checker dictionaries that can be downloaded and installed."

#${LangFileString} PathName 'Path to the file $\"xxx.exe$\"'
#${LangFileString} InvalidFolder 'The file $\"xxx.exe$\" is not in the specified path.'

#${LangFileString} DictionariesFailed 'Download of dictionary for language $\"$R3$\" failed.'

#${LangFileString} ConfigInfo "The following configuration of AstoCAD could take a while."

#${LangFileString} RunConfigureFailed "Could not run configure script."
${LangFileString} InstallRunning "The installer is already running!"
${LangFileString} AlreadyInstalled "AstoCAD ${APP_SERIES_KEY2} is already installed!$\r$\n\
				Do you nevertheless want to install AstoCAD over the existing version?"
${LangFileString} NewerInstalled "You are trying to install an older version of AstoCAD than what you have installed.$\r$\n\
				  If you really want this, you must uninstall the existing AstoCAD $OldVersionNumber before."

#${LangFileString} FinishPageMessage "Congratulations! AstoCAD has been installed successfully.$\r$\n\
#					$\r$\n\
#					(The first start of AstoCAD might take some seconds.)"
${LangFileString} FinishPageRun "Launch AstoCAD"

${LangFileString} UnNotInRegistryLabel "Unable to find AstoCAD in the registry.$\r$\n\
					Shortcuts on the desktop and in the Start Menu will not be removed."
${LangFileString} UnInstallRunning "You must close AstoCAD first!"
${LangFileString} UnNotAdminLabel "You must have administrator privileges to uninstall AstoCAD!"
${LangFileString} UnReallyRemoveLabel "Are you sure you want to completely remove AstoCAD and all of its components?"
${LangFileString} UnAstoCADPreferencesTitle 'AstoCAD$\'s user preferences'

#${LangFileString} SecUnProgDescription "Uninstalls xxx."
${LangFileString} SecUnPreferencesDescription 'Deletes AstoCAD$\'s configuration$\r$\n\
						(folder $\"$AppPre\username\$\r$\n\
						$AppSuff\$\r$\n\
						${APP_DIR_USERDATA}$\")$\r$\n\
						for you or for all users (if you are admin).'
${LangFileString} DialogUnPreferences 'You chose to delete the AstoCAD user configuration.$\r$\n\
						This will also delete all installed AstoCAD addons, and will affect the$\r$\n\
						preferences for all versions of AstoCAD.$\r$\n\
						Are you sure you want to proceed?'
${LangFileString} SecUnProgramFilesDescription "Uninstall AstoCAD and all of its components."

${LangFileString} DirNotEmptyWarning "This folder already contains files or folders:$\r$\n$INSTDIR$\r$\n$\r$\nChoose an empty folder to install AstoCAD."
${LangFileString} UnsafeLegacyFolder "Removing the old copy of AstoCAD could delete other files in this folder:$\r$\n$RegisteredDir$\r$\n$\r$\nRun Setup again and choose a new, empty folder. Then clean up the old folder by hand. Keep anything that isn't part of AstoCAD, and don't run the old uninstaller."
${LangFileString} RegisteredUninstallFailed "Setup couldn't remove the old copy of AstoCAD, so it didn't install the new one."
${LangFileString} InvalidInstallPath "AstoCAD Setup couldn't open this folder:$\r$\n$INSTDIR"
