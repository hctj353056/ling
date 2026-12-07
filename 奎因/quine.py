# 奎因（quine）：运行后输出自身的源代码
s = '# 奎因（quine）：运行后输出自身的源代码\ns = %r\nprint(s %% s)'
print(s % s)
