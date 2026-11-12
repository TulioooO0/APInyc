const { DataTypes } = require('sequelize');

module.exports = (sequelize) => {
  const Street = sequelize.define('Street', {
    gid: {
      type: DataTypes.INTEGER,
      primaryKey: true,
      autoIncrement: true
    },
    name: {
      type: DataTypes.STRING(100),
      allowNull: true
    },
    type: {
      type: DataTypes.STRING(50),
      allowNull: true
    },
    geom: {
      type: DataTypes.GEOMETRY('MULTILINESTRING', 26918),
      allowNull: true
    }
  }, {
    tableName: 'nyc_streets',
    timestamps: false
  });

  return Street;
};
