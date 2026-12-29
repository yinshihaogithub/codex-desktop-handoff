// 命令只启动一次。工具提前返回时，只收取原进程的后续输出，超时后保留现场。
const runHandoff = async ({cmd}) => {
  const options = {max_output_tokens:40000};
  let result = await tools.exec_command({cmd,...options});
  const id = result.session_id;
  let output = result.output ?? "";
  for (let i=0; result.session_id!=null && i<3; i++) {
    if (!Number.isSafeInteger(id) || result.session_id!==id || typeof tools.write_stdin!=="function") break;
    result = await tools.write_stdin({session_id:id,chars:"",yield_time_ms:5000,...options});
    output += result.output ?? "";
  }
  if (result.session_id!=null || !Number.isInteger(result.exit_code))
    throw Error("Helper result unknown. Check status. Do not repeat. / 命令结果不明，请核对状态，禁止重发");
  return {exit_code:result.exit_code,output};
};
