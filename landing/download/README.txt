Colocá acá el instalador compilado con el nombre exacto:

    VelaStudio_Installer.exe

(el que genera installer.iss / Inno Setup a partir de dist\VelaStudio\)

Los botones "Descargar" de la landing apuntan a este archivo por nombre
(ver landing/js/main.js, constante INSTALLER_PATH). Si cambiás el nombre
del instalador, actualizá esa constante también.

Este archivo no se sube a git (ver .gitignore) por su tamaño — subilo
directamente al hosting donde publiques la carpeta landing/.
