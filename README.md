# archive folder

## how to pass tests data results
1. send
tar -cvzf aa.tgz | base64


2. receive
echo "
" | base64 -d | tar zxvf 

