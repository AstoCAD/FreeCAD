/*
AstoCAD Installer Language File
Language: Japanese
*/

!insertmacro LANGFILE_EXT "Japanese"

${LangFileString} TEXT_INSTALL_CURRENTUSER "(現ユーザー用に導入を行う)"

${LangFileString} TEXT_WELCOME "このウィザードが、あなたの$(^NameDA)導入作業中のご案内をします。$\r$\n\
				$\r$\n\
				$_CLICK"

${LangFileString} TEXT_FINISH_WEBSITE "AstoCAD.comを開いて最新ニュースやサポート、ヒントなどを入手する"

${LangFileString} SecFileAssocTitle "ファイル関連付け"
${LangFileString} SecDesktopTitle "デスクトップ・アイコン"

${LangFileString} SecCoreDescription "AstoCADのファイル。"
${LangFileString} SecFileAssocDescription "拡張子が.FCStdのファイルは自動的にAstoCADで開かれる。"
${LangFileString} SecDesktopDescription "デスクトップ上のAstoCADアイコン"

${LangFileString} AlreadyInstalled "AstoCAD${APP_SERIES_KEY2}は既に導入済みです！$\r$\n\
				これらを承知の上で、既存のAstoCADを上書きしますか？"
${LangFileString} NewerInstalled "あなたは、既に導入済みのAstoCADよりも古い版を導入しようとしています。$\r$\n\
				  本当にそうしたいのであれば、既存の AstoCAD $OldVersionNumber をまず導入解除してください。"

${LangFileString} FinishPageRun "AstoCADを起動する"

${LangFileString} UnNotInRegistryLabel "レジストリにAstoCADが見当たりません。$\r$\n\
					デスクトップとスタートメニューのショートカットは削除されません。"
${LangFileString} UnInstallRunning "まずAstoCADを閉じてください！"
${LangFileString} UnNotAdminLabel "AstoCADの導入解除を行うには、管理者権限を持っていなくてはなりません！"
${LangFileString} UnReallyRemoveLabel "本当に、AstoCADとすべての附属コンポーネントを削除してしまう積もりですか？"
${LangFileString} UnAstoCADPreferencesTitle 'AstoCADのユーザー設定'

${LangFileString} SecUnPreferencesDescription 'ユーザー共通のAstoCADの設定フォルダ$\r$\n\
						$\"$AppPre\username\$\r$\n\
						$AppSuff\$\r$\n\
						${APP_DIR_USERDATA}$\")$\r$\n\
						を削除します。'
${LangFileString} SecUnProgramFilesDescription "AstoCADとすべての附属コンポーネントの導入解除を行います。"
