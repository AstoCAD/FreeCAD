/*
AstoCAD Installer Language File
Language: Portuguese
*/

!insertmacro LANGFILE_EXT "Portuguese"

${LangFileString} TEXT_INSTALL_CURRENTUSER "(Instalado para o Utilizador Atual)"

${LangFileString} TEXT_WELCOME "Este assistente de instalação irá guiá-lo através da instalação do $(^NameDA).$\r$\n\
				$\r$\n\
				$_CLICK"

${LangFileString} TEXT_FINISH_WEBSITE "Visite AstoCAD.com para as últimas notícias, suporte e dicas"

${LangFileString} SecFileAssocTitle "Associação dos ficheiros"
${LangFileString} SecDesktopTitle "Icone do ambiente de trabalho"

${LangFileString} SecCoreDescription "Os ficheiros AstoCAD."
${LangFileString} SecFileAssocDescription "Os ficheiros com a extensão .FCStd irão abrir automaticamente no AstoCAD."
${LangFileString} SecDesktopDescription "Um icone do AstoCAD no ambiente de trabalho."

${LangFileString} AlreadyInstalled "O AstoCAD ${APP_SERIES_KEY2} já está instalado!$\r$\n\
				Quer continuar na mesma a instalar o AstoCAD sobre a versão existente?"
${LangFileString} NewerInstalled "Está a tentar instalar uma versão mais antiga do que a que tem instalada.$\r$\n\
				  Se realmente quer fazer isto deve antes desinstalar o AstoCAD $OldVersionNumber."

${LangFileString} FinishPageRun "Lançar o AstoCAD"

${LangFileString} UnNotInRegistryLabel "Incapaz de encontrar o AstoCAD no registry.$\r$\n\
					Os atalhos para o ambiente de trabalho no menu Start não serão removidos."
${LangFileString} UnInstallRunning "Deve fechar o AstoCAD em primeiro lugar!"
${LangFileString} UnNotAdminLabel "Precisa de privilégios de administrador para desinstalar o AstoCAD!"
${LangFileString} UnReallyRemoveLabel "Tem a certeza que quer remover completamente o AstoCAD e todas as suas componentes?"
${LangFileString} UnAstoCADPreferencesTitle 'Preferências de utilizador do AstoCAD'

${LangFileString} SecUnPreferencesDescription 'Apaga as pastas de configuração do  AstoCAD$\r$\n\
						$\"$AppPre\username\$\r$\n\
						$AppSuff\$\r$\n\
						${APP_DIR_USERDATA}$\")$\r$\n\
						de todos os utilizadores.'
${LangFileString} SecUnProgramFilesDescription "Desinstala AstoCAD e todas as suas componentes."
